import os
import stat

from s7buntu import flasher

FAKE = r'''#!/bin/sh
case "$1" in
print-pit)
  printf 'Heimdall v1.4.2\n\nInitialising connection...\nDetecting device...\n'
  for p in BOOT:69632 DTBO:20480 VBMETA:16 USERDATA:224000000; do
    printf -- '--- Entry #0 ---\nBinary Type: 0 (AP)\nPartition Block Count: %s\nPartition Name: %s\n\n' "${p#*:}" "${p%%:*}"
  done ;;
flash)
  echo "$@" > "$FAKE_ARGS"
  printf 'Initialising connection...\nUploading VBMETA\n0%%'
  for i in 25 50 75 100; do printf '\b\b\b%d%%' $i; done
  printf '\nVBMETA upload successful\n\nUploading BOOT\n0%%\b\b50%%\b\b\b100%%\nBOOT upload successful\n' ;;
esac
'''


def _fake(tmp_path, monkeypatch):
    h = tmp_path / "heimdall"
    h.write_text(FAKE)
    h.chmod(h.stat().st_mode | stat.S_IEXEC)
    monkeypatch.delenv("APPDIR", raising=False)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_ARGS", str(tmp_path / "args"))


def test_read_pit(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    pit = flasher.read_pit()
    assert pit == {"BOOT": 69632, "DTBO": 20480, "VBMETA": 16, "USERDATA": 224000000}


def test_flash_progress(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch)
    prog, logs = [], []
    flasher.flash({"VBMETA": tmp_path / "v.img", "BOOT": tmp_path / "b.img"},
                  lambda p, pct: prog.append((p, pct)), logs.append)
    assert ("VBMETA", 100) in prog and ("BOOT", 50) in prog and prog[-1] == ("BOOT", 100)
    assert not any(l.endswith("%") for l in logs)
    args = (tmp_path / "args").read_text().split()
    assert args[:2] == ["flash", "--resume"] and "--BOOT" in args and "--VBMETA" in args


def test_flash_boot_uses_pit_spelling(tmp_path, monkeypatch):
    from s7buntu import pipeline
    _fake(tmp_path, monkeypatch)
    imgs = {}
    for p in ("BOOT", "DTBO", "VBMETA"):
        imgs[p] = tmp_path / f"{p}.img"
        imgs[p].write_bytes(b"x")
    pipeline.flash_boot(imgs, pipeline.Reporter())
    args = (tmp_path / "args").read_text().split()
    assert args.index("--VBMETA") < args.index("--DTBO") < args.index("--BOOT")


def test_flash_boot_refuses_other_tablets(tmp_path, monkeypatch):
    import pytest
    from s7buntu import pipeline
    _fake(tmp_path, monkeypatch)
    with pytest.raises(pipeline.PipelineError, match="RECOVERY_X"):
        pipeline.flash_boot({"RECOVERY_X": tmp_path / "r.img"}, pipeline.Reporter())
