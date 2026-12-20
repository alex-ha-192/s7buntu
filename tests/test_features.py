"""The tablet-side helpers of the optional "gaming" feature."""
import importlib.machinery
import importlib.util
import io
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"


def _fex_fetch():
    path = OVERLAY / "common/usr/libexec/s7buntu/fex-fetch"
    loader = importlib.machinery.SourceFileLoader("fex_fetch", str(path))
    spec = importlib.util.spec_from_loader("fex_fetch", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _deb(tmp_path):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:xz") as t:
        for name, body in [("./usr/bin/steam", b"#!/bin/sh\n"), ("./lib/udev/rules.d/60-steam-input.rules", b"#\n"),
                           ("./etc/apt/sources.list.d/steam.list", b"deb x\n")]:
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(body), 0o755
            t.addfile(ti, io.BytesIO(body))
    blob = data.getvalue()

    def member(name, body):
        hdr = f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(body):<10}`\n".encode()
        return hdr + body + (b"\n" if len(body) & 1 else b"")
    deb = tmp_path / "steam.deb"
    deb.write_bytes(b"!<arch>\n" + member("debian-binary", b"2.0\n") + member("control.tar.xz", b"x")
                    + member("data.tar.xz", blob))
    return deb


def test_deb_extract_keeps_usr_only_and_merges_lib(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    _fex_fetch().deb_extract(str(_deb(tmp_path)), str(root))
    assert (root / "usr/bin/steam").read_bytes() == b"#!/bin/sh\n"
    assert (root / "usr/lib/udev/rules.d/60-steam-input.rules").exists()
    assert not (root / "etc").exists()          # no apt sources on Fedora


def test_both_distributions_have_the_gaming_part():
    for d in ("fedora", "ubuntu"):
        f = OVERLAY / d / "usr/libexec/s7buntu/feature-gaming-distro"
        text = f.read_text()
        assert "install_fex()" in text and "install_steam_launcher()" in text and "ROOTFS_DISTRO=" in text
        subprocess.run(["sh", "-n", str(f)], check=True)


def test_init_merges_features(tmp_path):
    # The finalize step's merge, as written in installer/init
    init = (ROOT / "installer/init").read_text()
    assert "/run/s7buntu/files/features" in init and "sort -u" in init
    old, new = tmp_path / "features", tmp_path / "new"
    old.write_text("gaming\n")
    new.write_text("gaming\nBad Word\n../x\n")
    out = subprocess.run(f"cat {old} {new} | grep -E '^[a-z0-9-]+$' | sort -u", shell=True,
                         capture_output=True, text=True, check=True).stdout
    assert out == "gaming\n"


def test_install_steam_entry_is_wired_up():
    common = OVERLAY / "common"
    entry = (common / "usr/share/applications/s7buntu-install-steam.desktop").read_text()
    assert "Exec=/usr/libexec/s7buntu/install-steam" in entry
    policy = (common / "usr/share/polkit-1/actions/org.s7buntu.features.policy").read_text()
    assert "/usr/libexec/s7buntu/enable-feature" in policy
    for name in ("install-steam", "enable-feature", "features", "feature-gaming"):
        f = common / "usr/libexec/s7buntu" / name
        assert f.stat().st_mode & 0o111, f
        subprocess.run(["sh", "-n", str(f)], check=True)
    # Steam installed: the entry hides itself
    assert "NoDisplay=true" in (common / "usr/libexec/s7buntu/feature-gaming").read_text()
    # No spaces in overlay paths (the kernel's initramfs list splits at spaces)
    assert not [p for p in OVERLAY.rglob("*") if " " in p.name]


def test_lomiri_feature_is_ubuntu_only_and_wired_up():
    ubuntu = OVERLAY / "ubuntu/usr/libexec/s7buntu/feature-lomiri"
    assert ubuntu.stat().st_mode & 0o111
    subprocess.run(["sh", "-n", str(ubuntu)], check=True)
    text = ubuntu.read_text()
    for pkg in ("lomiri", "lomiri-desktop-session", "lomiri-greeter", "lomiri-keyboard",
                "mir-platform-graphics-gbm-kms"):
        assert pkg in text
    assert "wayland-sessions" in text                      # fails unless GDM gets a session entry
    assert not (OVERLAY / "fedora/usr/libexec/s7buntu/feature-lomiri").exists()
    common = OVERLAY / "common/usr/libexec/s7buntu"
    assert "lomiri" in (common / "features").read_text()
    assert "gaming|lomiri" in (common / "enable-feature").read_text()


def test_features_runner_skips_lomiri_when_the_distro_has_no_script(tmp_path):
    # Run the real runner against a state dir where only "lomiri" is wanted and
    # no feature-lomiri exists (Fedora): it must mark it done, not retry forever.
    script = (OVERLAY / "common/usr/libexec/s7buntu/features").read_text()
    libexec = tmp_path / "libexec"
    libexec.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    (state / "features").write_text("lomiri\n")
    script = (script.replace("/var/lib/s7buntu", str(state))
                    .replace("/usr/libexec/s7buntu", str(libexec)))
    run = tmp_path / "features"
    run.write_text(script)
    out = subprocess.run(["sh", str(run)], capture_output=True, text=True, check=True).stdout
    assert "not available on this distribution" in out
    assert (state / "features-done/lomiri").exists()
