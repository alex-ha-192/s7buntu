import hashlib
import lzma
import os
import shutil
import subprocess

import pytest

from s7buntu import diskimage

MiB = 1 << 20
need = pytest.mark.skipif(not (shutil.which("mkfs.ext4") and shutil.which("sfdisk")),
                          reason="needs e2fsprogs and util-linux")


def _fs(tmp_path, kind, label, size):
    p = tmp_path / f"{kind}.fs"
    with open(p, "wb") as f:
        f.truncate(size)
    if kind == "ext4":
        content = tmp_path / "content"
        content.mkdir(exist_ok=True)
        (content / "hello.txt").write_text("tablet\n" * 1000)
        (content / "random.bin").write_bytes(os.urandom(3 * MiB))
        subprocess.run(["mkfs.ext4", "-q", "-L", label, "-d", content, p], check=True)
    elif kind == "btrfs":
        subprocess.run(["mkfs.btrfs", "-q", "-L", label, p], check=True)
    elif kind == "vfat":
        subprocess.run(["mkfs.vfat", p], check=True, capture_output=True)
    return p


def _disk(tmp_path, label_type, parts):
    """parts: list of (sfdisk type, fs file)"""
    disk = tmp_path / "disk.img"
    start = 1 * MiB
    total = start + sum(os.path.getsize(f) for _, f in parts) + 2 * MiB
    with open(disk, "wb") as f:
        f.truncate(total)
    script = f"label: {label_type}\n"
    off = start
    for t, f in parts:
        size = os.path.getsize(f)
        script += f"start={off // 512}, size={size // 512}, type={t}\n"
        off += size
    subprocess.run(["sfdisk", "-q", disk], input=script.encode(), check=True)
    off = start
    with open(disk, "r+b") as d:
        for _, f in parts:
            d.seek(off)
            d.write(open(f, "rb").read())
            off += os.path.getsize(f)
    return disk


@need
def test_mbr_ext4_xz(tmp_path):
    boot = _fs(tmp_path, "vfat", "", 32 * MiB)
    root = _fs(tmp_path, "ext4", "writable", 64 * MiB)
    disk = _disk(tmp_path, "dos", [("c", boot), ("83", root)])
    xz = tmp_path / "disk.img.xz"
    with lzma.open(xz, "wb", preset=0) as o:
        o.write(disk.read_bytes())
    seen = []
    out = diskimage.extract_root(xz, tmp_path / "root.img", expect_fs="ext4",
                                 progress=lambda d, t: seen.append((d, t)))
    assert out.fs == "ext4" and out.label == "writable"
    assert (tmp_path / "root.img").read_bytes() == root.read_bytes()
    assert out.sha256 == hashlib.sha256(root.read_bytes()).hexdigest()
    assert seen[-1] == (64 * MiB, 64 * MiB)
    # Zero blocks became holes
    assert os.stat(tmp_path / "root.img").st_blocks * 512 < 64 * MiB


@need
@pytest.mark.skipif(not shutil.which("mkfs.btrfs"), reason="needs btrfs-progs")
def test_gpt_btrfs_picks_largest_linux(tmp_path):
    esp = _fs(tmp_path, "vfat", "", 32 * MiB)
    boot = _fs(tmp_path, "ext4", "boot", 40 * MiB)
    root = _fs(tmp_path, "btrfs", "fedora", 128 * MiB)
    disk = _disk(tmp_path, "gpt", [("C12A7328-F81F-11D2-BA4B-00A0C93EC93B", esp),
                                   ("0FC63DAF-8483-4772-8E79-3D69D8477DE4", boot),
                                   ("B921B045-1DF0-41C3-AF44-4C6F280D3FAE", root)])
    out = diskimage.extract_root(disk, tmp_path / "root.img", expect_fs="btrfs")
    assert (out.fs, out.label) == ("btrfs", "fedora")
    assert (tmp_path / "root.img").read_bytes() == root.read_bytes()


@need
def test_wrong_fs_is_rejected(tmp_path):
    root = _fs(tmp_path, "ext4", "writable", 16 * MiB)
    disk = _disk(tmp_path, "dos", [("83", root)])
    with pytest.raises(diskimage.ImageError):
        diskimage.extract_root(disk, tmp_path / "root.img", expect_fs="btrfs")
    assert not (tmp_path / "root.img").exists()


def test_data_ranges_cover_file(tmp_path):
    p = tmp_path / "sparse"
    with open(p, "wb") as f:
        f.truncate(10 * MiB)
        f.seek(3 * MiB)
        f.write(b"x" * 4096)
    runs = list(diskimage.data_ranges(p))
    assert sum(n for _, n, _ in runs) == 10 * MiB
    assert any(d and o <= 3 * MiB < o + n for o, n, d in runs)
