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
