"""The on-tablet device-data helper: LP metadata parsing and calibration files."""
import importlib.machinery
import importlib.util
import struct
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "overlay/common/usr/libexec/s7buntu/device-data"


def _load():
    sys.dont_write_bytecode = True       # keep __pycache__ out of the overlay
    loader = importlib.machinery.SourceFileLoader("device_data", str(SCRIPT))
    spec = importlib.util.spec_from_loader("device_data", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _super(path, parts):
    """Minimal Android LP metadata: geometry at 4 KiB, one metadata slot at 12 KiB."""
    names, extents = b"", b""
    ext_index = 0
    for name, exts in parts:
        names += name.encode().ljust(36, b"\0") + struct.pack("<IIII", 0, ext_index, len(exts), 0)
        for count, start in exts:
            extents += struct.pack("<QIQI", count, 0, start, 0)
            ext_index += 1
    tables = names + extents
    header = bytearray(128)
    header[:4] = b"0PLA"
    struct.pack_into("<I", header, 8, len(header))
    struct.pack_into("<I", header, 44, len(tables))
    struct.pack_into("<III", header, 80, 0, len(parts), 52)
    struct.pack_into("<III", header, 92, len(names), ext_index, 24)
    geometry = bytearray(4096)
    geometry[:4] = b"gDla"
    struct.pack_into("<II", geometry, 40, 65536, 2)
    img = bytearray(4096) + geometry + bytearray(4096) + header + tables
    path.write_bytes(bytes(img))


def test_super_extents(tmp_path):
    dd = _load()
    sup = tmp_path / "super"
    _super(sup, [("system_a", [(100, 2048)]), ("vendor_a", [(5000, 8192)])])
    assert dd.super_extents("vendor", str(sup)) == [(5000, 8192)]
    assert dd.super_extents("system", str(sup)) == [(100, 2048)]
    with pytest.raises(RuntimeError, match="product not found"):
        dd.super_extents("product", str(sup))


def test_super_without_lp_metadata(tmp_path):
    dd = _load()
    sup = tmp_path / "super"
    sup.write_bytes(b"\0" * 16384)
    with pytest.raises(RuntimeError, match="no LP geometry"):
        dd.super_extents("vendor", str(sup))


def test_board_revision_from_the_bootloader_arguments(tmp_path):
    dd = _load()
    args = tmp_path / "bootargs"
    # The device tree property is NUL-terminated
    args.write_bytes(b"console=null androidboot.revision=7 androidboot.serialno=X\0")
    assert dd.board_revision(str(args)) == "7"


def test_sensors_step_is_listed():
    dd = _load()
    assert "sensors" in dd.STEPS


def _superblock(path, sector, ext4):
    with open(path, "r+b") as f:
        f.seek(sector * 512 + 1024)
        f.write(b"\0" * 56 + b"\x53\xef" if ext4 else b"\xe2\xe1\xf5\xe0")


def test_split_vendor_is_joined_read_only(tmp_path, monkeypatch):
    """On an SM-T870 vendor is six pieces inside super: one read-only
    device-mapper device joins them in order, and is removed afterwards."""
    dd = _load()
    sup = tmp_path / "super"
    _super(sup, [("vendor_a", [(2383872, 12681216), (100352, 17596416), (8400, 18620416)])])
    _superblock(sup, 12681216, ext4=True)
    calls = []

    def run(*a, stdin=None):
        calls.append((a, stdin))
        return ""
    monkeypatch.setattr(dd, "run", run)
    with dd.Vendor(str(sup)) as m:
        assert calls[0][0][:3] == ("dmsetup", "create", "--readonly")
        assert calls[0][1].splitlines() == [
            f"0 2383872 linear {sup} 12681216",
            f"2383872 100352 linear {sup} 17596416",
            f"2484224 8400 linear {sup} 18620416"]
        assert calls[1][0][:5] == ("mount", "-o", "ro,noload", "-t", "ext4")
        assert calls[1][0][-2] == "/dev/mapper/s7buntu-vendor"
    assert calls[-1][0] == ("dmsetup", "remove", "s7buntu-vendor")
    assert not __import__("os").path.exists(m)


def test_single_piece_vendor_uses_a_read_only_loop(tmp_path, monkeypatch):
    dd = _load()
    sup = tmp_path / "super"
    _super(sup, [("vendor_a", [(5000, 8192)])])
    _superblock(sup, 8192, ext4=False)
    calls = []

    def run(*a, stdin=None):
        calls.append(a)
        return "/dev/loop7\n" if a[0] == "losetup" and "--find" in a else ""
    monkeypatch.setattr(dd, "run", run)
    with dd.Vendor(str(sup)):
        pass
    assert "--read-only" in calls[0] and str(8192 * 512) in calls[0]
    assert calls[1][:5] == ("mount", "-o", "ro", "-t", "erofs")
    assert calls[-1] == ("losetup", "--detach", "/dev/loop7")


def test_audio_paths_copies_the_stock_mixer_paths(tmp_path, monkeypatch):
    """The stock routing files are copied once from vendor (mounted read-only)."""
    import contextlib
    import types
    dd = _load()
    vendor = tmp_path / "vendor"
    (vendor / "etc").mkdir(parents=True)
    (vendor / "etc/mixer_paths_gts7l.xml").write_text("<mixer/>")
    (vendor / "etc/audio_platform_info.xml").write_text("<info/>")
    (vendor / "etc/other.xml").write_text("x")
    monkeypatch.setattr(dd, "Vendor", lambda: contextlib.nullcontext(str(vendor)))
    a = types.SimpleNamespace(audio=str(tmp_path / "out"))
    assert dd.audio_paths(a) == "2 files"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "audio_platform_info.xml", "mixer_paths_gts7l.xml"]
    assert dd.audio_paths(a) == "present"
    assert "audio-paths" in dd.STEPS
