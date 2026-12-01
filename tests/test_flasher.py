import os
import stat

from s7buntu import flasher

FAKE = r'''#!/bin/sh
case "$1" in
print-pit)
  printf 'Heimdall v1.4.2\n\nInitialising connection...\nDetecting device...\n'
  for p in BOOT:17408 DTBO:2560 VBMETA:16 USERDATA:28000000; do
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
    assert pit == {"BOOT": 17408, "DTBO": 2560, "VBMETA": 16, "USERDATA": 28000000}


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
        imgs[p].write_bytes(b"x" + b"\0" * 4095)
    pipeline.flash_boot(imgs, pipeline.Reporter())
    args = (tmp_path / "args").read_text().split()
    assert args.index("--VBMETA") < args.index("--DTBO") < args.index("--BOOT")


def test_flash_boot_refuses_other_tablets(tmp_path, monkeypatch):
    import pytest
    from s7buntu import pipeline
    _fake(tmp_path, monkeypatch)
    with pytest.raises(pipeline.PipelineError, match="RECOVERY_X"):
        pipeline.flash_boot({"RECOVERY_X": tmp_path / "r.img"}, pipeline.Reporter())


def _fit(tmp_path, blocks, content=b"ANDROID!" + b"k" * 1000):
    from s7buntu import pipeline
    boot = tmp_path / "boot.img"
    boot.write_bytes(content + b"\0" * (71303168 - len(content)))
    pit = {"BOOT": blocks, "USERDATA": 1}
    return content, pipeline.fit_to_pit({"BOOT": boot}, pit, {k: k for k in pit}, pipeline.Reporter())


def test_fit_to_pit_same_size_keeps_file(tmp_path):
    _, out = _fit(tmp_path, 17408)                     # 68 MiB, as on the Tab S7+
    assert out["BOOT"] == tmp_path / "boot.img"


def test_fit_to_pit_repads_to_tablet_size(tmp_path):
    content, out = _fit(tmp_path, 16384)               # a 64 MiB BOOT partition
    data = out["BOOT"].read_bytes()
    assert out["BOOT"].name == "boot.pit.img"
    assert len(data) == 16384 * 4096 and data.startswith(content) and data[len(content):].count(0) == len(data) - len(content)


def test_fit_to_pit_refuses_too_small(tmp_path):
    import pytest
    from s7buntu import pipeline
    with pytest.raises(pipeline.PipelineError, match="only"):
        _fit(tmp_path, 512, content=b"x" * (3 << 20))   # 2 MiB partition


REFUSING = r'''#!/bin/sh
case "$1" in
print-pit)
  for p in BOOT:17408 DTBO:2560 VBMETA:16 USERDATA:28000000; do
    printf -- 'Partition Block Count: %s\nPartition Name: %s\n\n' "${p#*:}" "${p%%:*}"
  done ;;
flash)
  echo "$@" >> "$FAKE_ARGS"
  if [ "$2" = "--resume" ]; then
    printf 'Initialising connection...\nBeginning session...\nERROR: Failed to begin session!\nReleasing device interface...\n'
    exit 1
  fi
  printf 'Uploading BOOT\n100%%\nBOOT upload successful\n' ;;
esac
'''


def test_refused_second_session_retries_after_reentry(tmp_path, monkeypatch):
    from s7buntu import pipeline
    _fake(tmp_path, monkeypatch)
    (tmp_path / "heimdall").write_text(REFUSING)
    waited = []
    monkeypatch.setattr(flasher, "wait_for_reentry", lambda cancelled: waited.append(1))
    imgs = {}
    for p in ("BOOT", "DTBO", "VBMETA"):
        imgs[p] = tmp_path / f"{p}.img"
        imgs[p].write_bytes(b"x" + b"\0" * 4095)
    stages = []

    class R(pipeline.Reporter):
        def stage(self, key, text):
            stages.append(text)

    pipeline.flash_boot(imgs, R())
    calls = (tmp_path / "args").read_text().splitlines()
    assert waited == [1]
    assert calls[0].startswith("flash --resume") and not calls[1].startswith("flash --resume")
    assert any("Restart Download Mode" in s for s in stages)


def test_other_flash_errors_are_not_retried(tmp_path, monkeypatch):
    import pytest
    _fake(tmp_path, monkeypatch)
    (tmp_path / "heimdall").write_text("#!/bin/sh\nprintf 'Uploading BOOT\\nERROR: Failed to send file part packet!\\n'\nexit 1\n")
    with pytest.raises(flasher.FlashError) as e:
        flasher.flash({"BOOT": tmp_path / "b.img"}, lambda p, c: None, lambda s: None)
    assert not isinstance(e.value, flasher.SessionRefused)


def test_wait_for_reentry_needs_leave_then_return(monkeypatch):
    seq = iter([object(), object(), None, None, object()])
    monkeypatch.setattr(flasher.time, "sleep", lambda s: None)
    flasher.wait_for_reentry(find=lambda: next(seq), poll=0)
