#!/bin/sh
# Build S7-buntu-x86_64.AppImage.
#
#   packaging/build-appimage.sh
#
# Needs: python3 (3.11+) with pip, cmake, a C++ compiler, libusb-1.0 development
# files, patchelf, rsvg-convert, git and network access to PyPI and GitHub.
set -eu
TOP=$(cd "$(dirname "$0")/.." && pwd)
B=$TOP/build/appimage
TP=${THIRD_PARTY:-$TOP/build/third_party}
mkdir -p "$B" "$TP"
VERSION=$(python3 -c "import sys; sys.path.insert(0, '$TOP/app'); import s7buntu; print(s7buntu.__version__)")

# Heimdall (MIT): the Download Mode flasher
if [ ! -x "$TP/heimdall/build/bin/heimdall" ]; then
	[ -d "$TP/heimdall" ] || git clone -q --depth 1 https://github.com/amo13/Heimdall "$TP/heimdall"
	cmake -S "$TP/heimdall" -B "$TP/heimdall/build" -DDISABLE_FRONTEND=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
		-DCMAKE_EXE_LINKER_FLAGS="-static-libstdc++ -static-libgcc" >/dev/null
	cmake --build "$TP/heimdall/build" -j"$(nproc)" >/dev/null
fi

# AppImage tooling
if [ ! -e "$TP/appimagetool" ]; then
	curl -sSL -o "$TP/appimagetool" \
		https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
	curl -sSL -o "$TP/runtime-x86_64" \
		https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64
	chmod +x "$TP/appimagetool"
fi

# Python app, frozen with its interpreter and Qt
python3 -m venv "$B/venv"
"$B/venv/bin/pip" install -q "PySide6-Essentials>=6.7" "pyinstaller>=6"
rm -rf "$B/dist" "$B/work"
"$B/venv/bin/pyinstaller" --noconfirm --clean --log-level WARN \
	--name s7buntu --windowed \
	--distpath "$B/dist" --workpath "$B/work" --specpath "$B" \
	--paths "$TOP/app" \
	--add-data "$TOP/app/s7buntu/data:s7buntu/data" \
	--exclude-module tkinter \
	--exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
	--exclude-module PySide6.QtNetwork --exclude-module PySide6.QtSql \
	--exclude-module PySide6.QtTest --exclude-module PySide6.QtOpenGL \
	"$TOP/packaging/entry.py"

A=$B/S7-buntu.AppDir
rm -rf "$A"
mkdir -p "$A/usr/lib" "$A/usr/bin" "$A/usr/share/applications" "$A/usr/share/icons/hicolor/scalable/apps" \
	"$A/usr/share/icons/hicolor/256x256/apps"
cp -a "$B/dist/s7buntu" "$A/usr/lib/s7buntu"
install -m755 "$TP/heimdall/build/bin/heimdall" "$A/usr/bin/heimdall"
cp -L "$(ldconfig -p | awk '/libusb-1.0.so.0 .*x86-64/ {print $NF; exit}')" "$A/usr/lib/libusb-1.0.so.0"
patchelf --set-rpath '$ORIGIN/../lib' "$A/usr/bin/heimdall"
install -m755 "$TOP/packaging/AppRun" "$A/AppRun"
cp "$TOP/packaging/s7buntu.desktop" "$A/s7buntu.desktop"
cp "$TOP/packaging/s7buntu.desktop" "$A/usr/share/applications/"
cp "$TOP/app/s7buntu/data/s7buntu.svg" "$A/usr/share/icons/hicolor/scalable/apps/s7buntu.svg"
rsvg-convert -w 256 -h 256 "$TOP/app/s7buntu/data/s7buntu.svg" -o "$A/usr/share/icons/hicolor/256x256/apps/s7buntu.png"
cp "$A/usr/share/icons/hicolor/256x256/apps/s7buntu.png" "$A/s7buntu.png"
ln -sf s7buntu.png "$A/.DirIcon"
for l in "$TOP/LICENSE" "$TP/heimdall/LICENSE"; do
	[ -e "$l" ] && cp "$l" "$A/usr/lib/s7buntu/LICENSE.$(basename "$(dirname "$l")")"
done

OUT=$TOP/build/S7-buntu-$VERSION-x86_64.AppImage
ARCH=x86_64 "$TP/appimagetool" --appimage-extract-and-run --no-appstream \
	--runtime-file "$TP/runtime-x86_64" "$A" "$OUT" >/dev/null
chmod +x "$OUT"
ls -l "$OUT"
