"""Pull the root filesystem partition out of an official distribution disk image.

The image is read as a stream (xz-compressed or raw), so nothing needs root,
loop devices or mounting. Only the root partition is written out, as a sparse
file whose holes are the all-zero blocks of the original.
"""
from __future__ import annotations

import hashlib
import lzma
import os
import struct
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Iterator

SECTOR = 512
BLOCK = 64 * 1024

MBR_LINUX_TYPES = {0x83}
GPT_LINUX_TYPES = {
    uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4"),  # Linux filesystem data
    uuid.UUID("b921b045-1df0-41c3-af44-4c6f280d3fae"),  # Linux root (ARM64)
    uuid.UUID("4f68bce3-e8cd-4db1-96e7-fbcaf984b709"),  # Linux root (x86-64), seen on some images
}


@dataclass
class Partition:
    index: int
    start: int  # bytes
    size: int   # bytes
    kind: str   # "linux" or other
    name: str = ""


@dataclass
class RootImage:
    path: Path
    size: int
    sha256: str
    fs: str
    label: str


class ImageError(Exception):
    pass


def open_stream(path: Path) -> BinaryIO:
    with open(path, "rb") as f:
        magic = f.read(6)
    if magic == b"\xfd7zXZ\x00":
        return lzma.open(path, "rb")
    return open(path, "rb")


def parse_partitions(head: bytes) -> list[Partition]:
    """Partitions from the first sectors of a disk (GPT preferred, MBR otherwise)."""
    if len(head) < 2 * SECTOR or head[510:512] != b"\x55\xaa":
        raise ImageError("no partition table found")
    if head[SECTOR:SECTOR + 8] == b"EFI PART":
        return _parse_gpt(head)
    parts = []
    for i in range(4):
        e = head[446 + 16 * i: 446 + 16 * (i + 1)]
        ptype = e[4]
        lba, count = struct.unpack_from("<II", e, 8)
        if ptype == 0 or count == 0:
            continue
        if ptype == 0xEE:
            raise ImageError("protective MBR without a readable GPT")
        parts.append(Partition(i + 1, lba * SECTOR, count * SECTOR,
                               "linux" if ptype in MBR_LINUX_TYPES else f"mbr:{ptype:#x}"))
    return parts


def _parse_gpt(head: bytes) -> list[Partition]:
    hdr = head[SECTOR:2 * SECTOR]
    entries_lba, = struct.unpack_from("<Q", hdr, 72)
    count, esize = struct.unpack_from("<II", hdr, 80)
    start = entries_lba * SECTOR
    if start + count * esize > len(head):
        raise ImageError("GPT entries beyond the first megabytes of the image")
    parts = []
    for i in range(count):
        e = head[start + i * esize: start + (i + 1) * esize]
        tguid = uuid.UUID(bytes_le=e[0:16])
        if tguid.int == 0:
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        name = e[56:128].decode("utf-16-le", "ignore").rstrip("\x00")
        parts.append(Partition(i + 1, first * SECTOR, (last - first + 1) * SECTOR,
                               "linux" if tguid in GPT_LINUX_TYPES else str(tguid), name))
    return parts


def choose_root(parts: list[Partition]) -> Partition:
    linux = [p for p in parts if p.kind == "linux"]
    if not linux:
        raise ImageError("image has no Linux partition")
    return max(linux, key=lambda p: p.size)


def probe_fs(sb: bytes) -> tuple[str, str]:
    """(fstype, label) from the first 0x11000 bytes of a partition."""
    if len(sb) >= 1144 and sb[1080:1082] == b"\x53\xef":
        return "ext4", sb[1024 + 120:1024 + 136].split(b"\0")[0].decode("utf-8", "replace")
    if len(sb) >= 0x10000 + 0x12B + 256 and sb[0x10040:0x10048] == b"_BHRfS_M":
        return "btrfs", sb[0x1012B:0x1012B + 256].split(b"\0")[0].decode("utf-8", "replace")
    return "unknown", ""


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return bytes(buf)


def extract_root(image: Path, out: Path, expect_fs: str | None = None,
                 progress: Callable[[int, int], None] | None = None,
                 cancelled: Callable[[], bool] = lambda: False) -> RootImage:
    """Write the image's root partition to `out` (sparse). Single pass over the stream."""
    head_size = 8 << 20
    with open_stream(image) as s:
        head = _read_exact(s, head_size)
        root = choose_root(parse_partitions(head))
        pos = len(head)
        h = hashlib.sha256()
        tmp = out.with_name(out.name + ".part")
        written = 0
        with open(tmp, "wb") as o:
            o.truncate(root.size)
            # Part of the partition may already be inside `head`
            def feed(data: bytes, part_off: int):
                nonlocal written
                for i in range(0, len(data), BLOCK):
                    blk = data[i:i + BLOCK]
                    h.update(blk)
                    if blk.count(0) != len(blk):
                        o.seek(part_off + i)
                        o.write(blk)
                written = part_off + len(data)
                if progress:
                    progress(written, root.size)

            end = root.start + root.size
            if root.start < pos:
                feed(head[root.start:min(pos, end)], 0)
            # Skip to the partition
            while pos < root.start:
                n = len(s.read(min(BLOCK * 64, root.start - pos)))
                if n == 0:
                    raise ImageError("image ends before the root partition")
                pos += n
            pos = max(pos, root.start + written)
            while pos < end:
                if cancelled():
                    raise InterruptedError("cancelled")
                data = _read_exact(s, min(BLOCK * 64, end - pos))
                if not data:
                    raise ImageError("image ends inside the root partition")
                feed(data, pos - root.start)
                pos += len(data)
    with open(tmp, "rb") as f:
        fs, label = probe_fs(f.read(0x11000))
    if fs == "unknown":
        tmp.unlink()
        raise ImageError("the largest Linux partition holds no ext4 or btrfs filesystem")
    if expect_fs and fs != expect_fs:
        tmp.unlink()
        raise ImageError(f"expected a {expect_fs} root filesystem, found {fs}")
    tmp.replace(out)
    return RootImage(out, root.size, h.hexdigest(), fs, label)


def data_ranges(path: Path, block: int = 4096) -> Iterator[tuple[int, int, bool]]:
    """(offset, length, is_data) runs covering the file, from SEEK_DATA/SEEK_HOLE."""
    size = path.stat().st_size
    fd = os.open(path, os.O_RDONLY)
    try:
        off = 0
        while off < size:
            try:
                d = os.lseek(fd, off, os.SEEK_DATA)
            except OSError:
                d = size
            if d > off:
                yield off, d - off, False
            if d >= size:
                break
            hole = os.lseek(fd, d, os.SEEK_HOLE)
            yield d, hole - d, True
            off = hole
    finally:
        os.close(fd)
