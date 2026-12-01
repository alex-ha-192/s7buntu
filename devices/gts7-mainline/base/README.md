# Bundled base patches

These are the Tab S7+ mainline patches (`linux-patches/`) and defconfig
(`config/gts7xl_defconfig`) from https://github.com/JeyKul/gts7xl-mainline,
copied from commit 96eb692 (content identical to 0d1d499 after upstream
rewrote its history on 2026-12-01).

They are bundled here so the kernel build no longer depends on a commit ID
in someone else's repository. The patches are kernel changes under
GPL-2.0-only; the upstream repository's own licence is in LICENSE.upstream.

To refresh them, copy the same two paths from a newer upstream checkout and
rebuild.
