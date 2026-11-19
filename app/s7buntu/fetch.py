"""Find, download and verify distribution images and kernel packages."""
from __future__ import annotations

import hashlib
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__

Progress = Callable[[int, int], None]  # (done, total) bytes; total 0 if unknown

USER_AGENT = f"S7-buntu/{__version__} (+image flasher for Galaxy Tab S7)"
CHUNK = 1 << 20


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    d = Path(base) / "s7buntu"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _open(url: str, headers: dict | None = None, timeout: float = 60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)


def get_text(url: str) -> str:
    with _open(url) as r:
        return r.read().decode("utf-8", "replace")


@dataclass
class Remote:
    url: str
    name: str
    sha256: str | None


def find_in_index(index_url: str, regex: str) -> list[str]:
    """File names in an HTTP directory listing that fully match regex, newest last."""
    html = get_text(index_url)
    pat = re.compile(regex)
    names = {m for m in re.findall(r'href="([^"?#/]+)"', html)
             if pat.fullmatch(urllib.parse.unquote(m))}
    return sorted((urllib.parse.unquote(n) for n in names), key=_natural)


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def parse_checksums(text: str) -> dict[str, str]:
    """SHA256 sums from Ubuntu SHA256SUMS or Fedora CHECKSUM (clear-signed) files."""
    sums = {}
    for line in text.splitlines():
        m = re.match(r"^SHA256 \((.+)\) = ([0-9a-fA-F]{64})\s*$", line)  # Fedora / BSD style
        if m:
            sums[m.group(1)] = m.group(2).lower()
            continue
        m = re.match(r"^([0-9a-fA-F]{64}) [ *](.+)$", line)  # GNU coreutils style
        if m:
            sums[m.group(2).strip()] = m.group(1).lower()
    return sums


def resolve_distro_image(distro) -> Remote:
    names = find_in_index(distro.index_url, distro.image_regex)
    if not names:
        raise RuntimeError(f"No {distro.name} image found at {distro.index_url}")
    name = names[-1]
    sums: dict[str, str] = {}
    if distro.checksum_file:
        sums = parse_checksums(get_text(urllib.parse.urljoin(distro.index_url, distro.checksum_file)))
    elif distro.checksum_regex:
        for c in find_in_index(distro.index_url, distro.checksum_regex):
            sums.update(parse_checksums(get_text(urllib.parse.urljoin(distro.index_url, c))))
    sha = sums.get(name)
    if not sha:
        raise RuntimeError(f"No published SHA-256 for {name}; refusing to use an unverified image")
    return Remote(urllib.parse.urljoin(distro.index_url, name), name, sha)


def sha256_file(path: Path, progress: Progress | None = None) -> str:
    h = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK * 4):
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return h.hexdigest()


def download(remote: Remote, dest_dir: Path | None = None, progress: Progress | None = None,
             cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Download with resume; verify SHA-256 when known. Returns the local path."""
    dest_dir = dest_dir or cache_dir()
    dest = dest_dir / remote.name
    ok_marker = dest.with_name(dest.name + ".verified")
    if dest.exists() and ok_marker.exists() and ok_marker.read_text().strip() == (remote.sha256 or ""):
        return dest
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    with _open(remote.url, headers) as r:
        if have and r.status != 206:
            have = 0  # server ignored the range: start over
        total = have + int(r.headers.get("Content-Length") or 0)
        with open(part, "ab" if have else "wb") as f:
            done = have
            while chunk := r.read(CHUNK):
                if cancelled():
                    raise InterruptedError("download cancelled")
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    if remote.sha256:
        got = sha256_file(part)
        if got != remote.sha256:
            part.unlink()
            raise RuntimeError(f"{remote.name}: checksum mismatch (got {got}, expected {remote.sha256})")
    part.replace(dest)
    ok_marker.write_text(remote.sha256 or "")
    return dest


def github_release_asset(repo: str, tag: str, asset: str) -> Remote:
    """A release asset of github.com/<repo>; SHA-256 from <asset>.sha256 when published."""
    base = f"https://github.com/{repo}/releases/download/{tag}/"
    sha = None
    try:
        sha = get_text(base + asset + ".sha256").split()[0].lower()
    except Exception:
        pass
    return Remote(base + asset, asset, sha)
