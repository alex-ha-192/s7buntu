import os
import shutil
import subprocess
import struct

import pytest

from s7buntu import bootimg


def test_roundtrip_v1():
    img = bootimg.BootImage(kernel=os.urandom(12345) + b"DTB", ramdisk=b"\0", cmdline="console=tty0 s7.distro=fedora")
    data = img.pack()
    assert len(data) % 2048 == 0
    back = bootimg.BootImage.unpack(data)
    assert back.kernel == img.kernel
    assert back.ramdisk == b"\0"
    assert back.cmdline == img.cmdline
    assert back.base == 0x10000000 and back.ramdisk_offset == 0x01000000 and back.tags_offset == 0x100


def test_long_cmdline_uses_extra_field():
    cmd = "x" * 700
    back = bootimg.BootImage.unpack(bootimg.BootImage(kernel=b"k", cmdline=cmd).pack())
    assert back.cmdline == cmd


def _mkbootimg(tmp_path, *args):
    # Ubuntu's mkbootimg package lacks its gki module, which v0-v2 never use
    stub = tmp_path / "stub" / "gki"
    stub.mkdir(parents=True, exist_ok=True)
    (stub / "__init__.py").write_text("")
    (stub / "generate_gki_certificate.py").write_text("def generate_gki_certificate(*a, **k): pass\n")
    env = dict(os.environ, PYTHONPATH=str(tmp_path / "stub"))
    subprocess.run(["mkbootimg", *map(str, args)], check=True, env=env)


@pytest.mark.skipif(not shutil.which("mkbootimg"), reason="AOSP mkbootimg not installed")
def test_matches_aosp_mkbootimg(tmp_path):
    kernel = os.urandom(50000)
    (tmp_path / "k").write_bytes(kernel)
    (tmp_path / "r").write_bytes(b"\0")
    ref = tmp_path / "ref.img"
    _mkbootimg(tmp_path, "--header_version", "1", "--pagesize", "2048", "--base", "0x10000000",
                    "--kernel_offset", "0x00008000", "--ramdisk_offset", "0x01000000",
                    "--tags_offset", "0x00000100", "--kernel", tmp_path / "k", "--ramdisk", tmp_path / "r",
                    "--cmdline", "console=tty0 quiet", "-o", ref)
    ours = bootimg.BootImage(kernel=kernel, ramdisk=b"\0", cmdline="console=tty0 quiet").pack()
    assert ours == ref.read_bytes()


@pytest.mark.skipif(not shutil.which("mkbootimg"), reason="AOSP mkbootimg not installed")
def test_v2_with_dtb_matches_aosp(tmp_path):
    kernel, dtb = os.urandom(40000), os.urandom(3000)
    (tmp_path / "k").write_bytes(kernel)
    (tmp_path / "r").write_bytes(b"\0")
    (tmp_path / "d").write_bytes(dtb)
    ref = tmp_path / "ref.img"
    _mkbootimg(tmp_path, "--header_version", "2", "--pagesize", "4096", "--base", "0",
                    "--kernel", tmp_path / "k", "--ramdisk", tmp_path / "r", "--dtb", tmp_path / "d",
                    "--cmdline", "a=b", "-o", ref)
    ours = bootimg.BootImage(kernel=kernel, dtb=dtb, cmdline="a=b", header_version=2,
                             pagesize=4096, base=0).pack()
    assert ours == ref.read_bytes()


def test_pad_to_partition():
    assert len(bootimg.pad_to_partition(b"abc", 4096)) == 4096
    with pytest.raises(ValueError):
        bootimg.pad_to_partition(b"x" * 10, 5)


def test_vbmeta_disabled_layout():
    v = bootimg.vbmeta_disabled()
    assert len(v) == 4096 and v[:4] == b"AVB0"
    major, minor = struct.unpack_from(">II", v, 4)
    assert (major, minor) == (1, 0)
    assert struct.unpack_from(">I", v, 28)[0] == 0          # algorithm NONE
    assert struct.unpack_from(">I", v, 120)[0] == 3         # both disable flags
    assert struct.unpack_from(">QQ", v, 12) == (0, 0)       # no auth/aux blocks
