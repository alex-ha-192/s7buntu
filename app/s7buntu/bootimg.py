"""Android boot images (header v0-v2) and an AVB-disabled vbmeta image.

Written from the AOSP format description (system/tools/mkbootimg); no Android
tools are needed at run time.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

BOOT_MAGIC = b"ANDROID!"


def _pad(data: bytes, page: int) -> bytes:
    return data + b"\0" * (-len(data) % page)


@dataclass
class BootImage:
    kernel: bytes
    ramdisk: bytes = b"\0"
    second: bytes = b""
    dtb: bytes = b""
    cmdline: str = ""
    header_version: int = 1
    pagesize: int = 2048
    base: int = 0x10000000
    kernel_offset: int = 0x00008000
    ramdisk_offset: int = 0x01000000
    second_offset: int = 0x00F00000
    tags_offset: int = 0x00000100
    dtb_offset: int = 0x01F00000
    os_version: int = 0
    name: str = ""

    def pack(self) -> bytes:
        if self.header_version not in (0, 1, 2):
            raise ValueError("only boot image header versions 0-2 are supported")
        if self.dtb and self.header_version < 2:
            raise ValueError("a separate DTB needs header version 2 (append it to the kernel instead)")
        cmd = self.cmdline.encode()
        if len(cmd) > 512 + 1024 - 2:
            raise ValueError("kernel command line too long")
        cmd_main, cmd_extra = cmd[:511], cmd[511:]

        sha = hashlib.sha1()
        for blob in (self.kernel, self.ramdisk, self.second):
            sha.update(blob)
            sha.update(struct.pack("<I", len(blob)))
        if self.header_version >= 1:
            sha.update(struct.pack("<I", 0))  # no recovery DTBO
        if self.header_version >= 2:
            sha.update(self.dtb)
            sha.update(struct.pack("<I", len(self.dtb)))
        img_id = sha.digest().ljust(32, b"\0")

        hdr = struct.pack(
            "<8s10I16s512s32s1024s",
            BOOT_MAGIC,
            len(self.kernel), self.base + self.kernel_offset,
            len(self.ramdisk), self.base + self.ramdisk_offset,
            len(self.second), (self.base + self.second_offset) if self.second else 0,
            self.base + self.tags_offset,
            self.pagesize,
            self.header_version,
            self.os_version,
            self.name.encode()[:15].ljust(16, b"\0"),
            cmd_main.ljust(512, b"\0"),
            img_id,
            cmd_extra.ljust(1024, b"\0"),
        )
        if self.header_version >= 1:
            size = len(hdr) + 4 + 8 + 4 + (4 + 8 if self.header_version >= 2 else 0)
            hdr += struct.pack("<IQI", 0, 0, size)
            if self.header_version >= 2:
                hdr += struct.pack("<IQ", len(self.dtb), self.base + self.dtb_offset)
        out = _pad(hdr, self.pagesize)
        for blob in (self.kernel, self.ramdisk, self.second):
            out += _pad(blob, self.pagesize)
        if self.header_version >= 2:
            out += _pad(self.dtb, self.pagesize)
        return out

    @classmethod
    def unpack(cls, data: bytes) -> "BootImage":
        if data[:8] != BOOT_MAGIC:
            raise ValueError("not an Android boot image")
        (ks, ka, rs, ra, ss, sa, ta, page, ver, osv) = struct.unpack_from("<10I", data, 8)
        name = data[48:64].split(b"\0")[0].decode()
        cmd = data[64:576].split(b"\0")[0] + data[608:1632].split(b"\0")[0]
        off = page
        kernel = data[off:off + ks]; off += -(-ks // page) * page
        ramdisk = data[off:off + rs]; off += -(-rs // page) * page
        second = data[off:off + ss]; off += -(-ss // page) * page
        dtb, dtb_addr = b"", 0
        if ver >= 2:
            dtb_size, dtb_addr = struct.unpack_from("<IQ", data, 1648)
            dtb = data[off:off + dtb_size]
        base = ka - 0x8000
        img = cls(kernel=kernel, ramdisk=ramdisk, second=second, dtb=dtb, cmdline=cmd.decode(),
                  header_version=ver, pagesize=page, base=base, kernel_offset=ka - base,
                  ramdisk_offset=ra - base, second_offset=sa - base, tags_offset=ta - base,
                  os_version=osv, name=name)
        if ver >= 2:
            img.dtb_offset = dtb_addr - base
        return img


def pad_to_partition(image: bytes, size: int) -> bytes:
    """Fill the whole partition: stale data after the image (an old AVB footer
    at the end of the partition) makes the Samsung bootloader reject it."""
    if len(image) > size:
        raise ValueError(f"image is {len(image)} bytes, the partition only {size}")
    return image + b"\0" * (size - len(image))


def vbmeta_disabled(padding: int = 4096) -> bytes:
    """An unsigned vbmeta image with verification and dm-verity disabled
    (what `avbtool make_vbmeta_image --flags 3 --padding_size 4096` writes)."""
    # AvbVBMetaImageHeader (libavb/avb_vbmeta_image.h), big-endian, 256 bytes
    hdr = bytearray(256)
    hdr[0:4] = b"AVB0"
    struct.pack_into(">II", hdr, 4, 1, 0)        # libavb 1.0
    struct.pack_into(">QQ", hdr, 12, 0, 0)       # auth/aux block sizes
    struct.pack_into(">I", hdr, 28, 0)           # algorithm NONE
    # hash, signature, public key, metadata, descriptor offsets/sizes: all zero
    struct.pack_into(">Q", hdr, 112, 0)          # rollback index
    struct.pack_into(">I", hdr, 120, 3)          # flags
    struct.pack_into(">I", hdr, 124, 0)          # rollback index location
    release = b"avbtool 1.3.0 (s7buntu)"
    hdr[128:128 + len(release)] = release
    return bytes(hdr).ljust(padding, b"\0")
