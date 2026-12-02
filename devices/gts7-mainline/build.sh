#!/bin/sh
# Build the S7-buntu mainline device package for the Galaxy Tab S7 (gts7lwifi, gts7l).
#
#   devices/gts7-mainline/build.sh [workdir]
#
# Output: <workdir>/s7buntu-kernel-mainline.tar.xz containing
#   manifest.json        kernel release, DTB names, file checksums
#   Image.gz             kernel with the S7-buntu initramfs built in
#   dtbs/*.dtb           one per supported tablet, plus experimental
#                        native-display variants
#   modules.tar.xz       modules/<release>/..., installed into the system by
#                        the installer (kept out of the kernel image so the
#                        bootloader loads a normal-sized kernel)
#
# Needs: git, make, gcc-aarch64-linux-gnu, libc6-dev-arm64-cross, bc, bison, flex, libssl-dev, cpio,
# python3, xz. Runs as an ordinary user.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(cd "$HERE/../.." && pwd)
WORK=${1:-$TOP/build/kernel}
JOBS=${JOBS:-$(nproc)}

LINUX_URL=${LINUX_URL:-https://github.com/gregkh/linux.git}
LINUX_TAG=v7.3
# Tab S7+ mainline work this port builds on (MIT/GPL-2.0, see its README)
BASE_COMMIT=96eb692fd477a341e5180fba4defb1003adac5e2  # bundled copy, see base/README.md
BUSYBOX_URL=https://github.com/mirror/busybox.git
BUSYBOX_TAG=1_36_1

export ARCH=arm64 CROSS_COMPILE=${CROSS_COMPILE:-aarch64-linux-gnu-}
# No "+" suffix from the patched tree: the release must match the modules directory
export LOCALVERSION=
CC=${CROSS_COMPILE}gcc
mkdir -p "$WORK"
# Absolute: make -C would resolve a relative O= from inside the kernel tree
WORK=$(cd "$WORK" && pwd)
cd "$WORK"

step() { printf '\n==> %s\n' "$*"; }

step "Sources"
rm -rf base
cp -r "$HERE/base" base
if [ ! -d linux ]; then
	git clone -q --depth 1 -b "$LINUX_TAG" "$LINUX_URL" linux
	git -C linux config user.name s7buntu
	git -C linux config user.email s7buntu@localhost
	git -C linux am -q "$PWD"/base/linux-patches/*.patch
	git -C linux am -q "$HERE"/patches/*.patch
fi
if [ ! -x busybox/busybox ]; then
	[ -d busybox ] || git clone -q --depth 1 -b "$BUSYBOX_TAG" "$BUSYBOX_URL" busybox
	make -C busybox -s defconfig >/dev/null
	sed -i 's/^# CONFIG_STATIC is not set/CONFIG_STATIC=y/; s/^CONFIG_TC=y/# CONFIG_TC is not set/' busybox/.config
	if ! make -C busybox -s -j"$JOBS" >busybox.log 2>&1; then
		tail -40 busybox.log >&2
		echo "busybox build failed (static aarch64 build needs libc6-dev-arm64-cross)" >&2
		exit 1
	fi
fi

step "Kernel configuration"
K="make -C linux O=$WORK/out -s"
mkdir -p out
cp base/config/gts7xl_defconfig linux/arch/arm64/configs/gts7_defconfig
$K gts7_defconfig >/dev/null 2>&1
linux/scripts/kconfig/merge_config.sh -m -O out out/.config "$HERE/s7buntu.config" >/dev/null
$K olddefconfig

step "Kernel, device trees and modules"
$K -j"$JOBS" Image dtbs modules
KREL=$(cat out/include/config/kernel.release)
rm -rf modroot && $K INSTALL_MOD_PATH="$WORK/modroot" INSTALL_MOD_STRIP=1 modules_install
rm -f modroot/lib/modules/"$KREL"/build modroot/lib/modules/"$KREL"/source

step "Initramfs"
I=$WORK/initramfs
rm -rf "$I"; mkdir -p "$I"/bin "$I"/s7
install -m755 "$TOP"/installer/init "$I"/init
install -m755 busybox/busybox "$I"/bin/busybox
$CC -static -O2 -Wall -o "$I"/bin/s7tool "$TOP"/installer/s7tool.c
$CC -static -O2 -o "$I"/bin/usbroute "$TOP"/installer/usbroute.c
${CROSS_COMPILE}strip "$I"/bin/s7tool "$I"/bin/usbroute
cp -a "$TOP"/overlay "$I"/s7/overlay
# The installed system sets up the same USB link (s7buntu-usb-net)
install -m755 "$I"/bin/usbroute "$I"/s7/overlay/common/usr/libexec/s7buntu/usbroute
# Sensor DSP client (screen rotation, automatic brightness), from the Tab S7+ project
$CC -static -O2 -std=gnu11 -Wall -o "$I"/s7/overlay/common/usr/libexec/s7buntu/gts7xl-sensord \
	"$TOP"/devices/gts7-mainline/sensord/src/*.c
${CROSS_COMPILE}strip "$I"/s7/overlay/common/usr/libexec/s7buntu/gts7xl-sensord
VERSION=$(git -C "$TOP" describe --always --dirty 2>/dev/null || date +%Y%m%d%H%M)
echo "$VERSION" > "$I"/s7/VERSION
# Built into the kernel: the Samsung bootloader gets an empty ramdisk
cat > initramfs.list <<EOF
dir /dev 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/kmsg 0644 0 0 c 1 11
EOF
./linux/scripts/config --file out/.config \
	--set-str INITRAMFS_SOURCE "$I $WORK/initramfs.list" \
	--set-val INITRAMFS_ROOT_UID "$(id -u)" --set-val INITRAMFS_ROOT_GID "$(id -g)" \
	--enable INITRAMFS_COMPRESSION_XZ
$K olddefconfig
$K -j"$JOBS" Image

step "Package"
P=$WORK/pkg
rm -rf "$P"; mkdir -p "$P"/dtbs
gzip -9nc out/arch/arm64/boot/Image > "$P"/Image.gz
tar -C modroot/lib -cJf "$P"/modules.tar.xz modules
for d in gts7lwifi gts7l gts7lwifi-native-display gts7l-native-display; do
	cp out/arch/arm64/boot/dts/qcom/sm8250-samsung-$d.dtb "$P"/dtbs/$d.dtb
done
python3 - "$P" "$KREL" "$VERSION" "$BASE_COMMIT" <<'EOF'
import hashlib, json, os, sys
p, krel, version, base = sys.argv[1:]
files = {}
for root, _, names in os.walk(p):
    for n in names:
        f = os.path.join(root, n)
        files[os.path.relpath(f, p)] = hashlib.sha256(open(f, "rb").read()).hexdigest()
json.dump({
    "format": 1,
    "kernel": "mainline",
    "kernel_release": krel,
    "s7buntu_version": version,
    "base_commit": base,
    "devices": {"gts7lwifi": "dtbs/gts7lwifi.dtb", "gts7l": "dtbs/gts7l.dtb"},
    # Optional device trees; the app offers them as experimental choices
    "variants": {
        "gts7lwifi": {"native-display": "dtbs/gts7lwifi-native-display.dtb"},
        "gts7l": {"native-display": "dtbs/gts7l-native-display.dtb"},
    },
    "image": "Image.gz",
    "modules": "modules.tar.xz",
    "files": files,
}, open(os.path.join(p, "manifest.json"), "w"), indent=2)
EOF
# Members are already compressed: store them as they are
tar -C "$P" -cf "$WORK"/s7buntu-kernel-mainline.tar manifest.json Image.gz dtbs modules.tar.xz
xz -0 -T0 -f "$WORK"/s7buntu-kernel-mainline.tar
ls -l "$WORK"/s7buntu-kernel-mainline.tar.xz
echo "kernel release: $KREL"
