#!/bin/bash
# Build the reviewed AppDPI source with the same armsr toolchain as E5 userspace.
set -euo pipefail
TOP=$(cd "$(dirname "$0")/.." && pwd)
SRC=$TOP/work/appdpi-source-lf
APPDPI_COMMIT=4a39b44d7e9b9f3719ccaed2f7ed050000a8b4e9
APPDPI_SHORT=4a39b44
[ "$(cat "$SRC/.source-commit")" = "$APPDPI_COMMIT" ]
if ! patch -d "$SRC" -p1 -R --dry-run < "$TOP/tools/appdpi-4a39b44-tests.patch" 2>/dev/null; then
 patch -d "$SRC" -p1 --dry-run < "$TOP/tools/appdpi-4a39b44-tests.patch"
 patch -d "$SRC" -p1 < "$TOP/tools/appdpi-4a39b44-tests.patch"
fi
python3 "$TOP/tools/patch-appdpi-bpf-subkey.py" "$SRC/src/bpf/appdpi_tc.c"
C_INCLUDE_PATH=/usr/include/x86_64-linux-gnu sh "$SRC/scripts/build-bpf.sh"
C_INCLUDE_PATH=/usr/include/x86_64-linux-gnu sh "$SRC/scripts/build-bpf.sh" --check
python3 "$SRC/tools/export_apps.py" \
  --rulepack "$SRC/rules/panabit.rulepack" \
  --out "$SRC/openwrt/appdpi/files/apps.json"
docker run --rm -e FORCE_UNSAFE_CONFIGURE=1 -e APPDPI_COMMIT="$APPDPI_COMMIT" -e APPDPI_SHORT="$APPDPI_SHORT" \
  -v e5-openwrt-src:/build -v "$TOP:/source" unisoc-hostapd-build bash -euc '
cd /build/openwrt
test -f staging_dir/.e5-toolchain-ok
./scripts/feeds install libpcap luci-base
if [ -e package/appdpi ] || [ -L package/appdpi ]; then
 test -L package/appdpi && test "$(readlink package/appdpi)" = /source/work/appdpi-source-lf/openwrt
else
 ln -s /source/work/appdpi-source-lf/openwrt package/appdpi
fi
for spec in appdpi appdpi-rulepack appdpi-urlpack luci-app-appdpi luci-i18n-appdpi-zh-cn; do
 grep -qx "CONFIG_PACKAGE_${spec}=m" .config || echo "CONFIG_PACKAGE_${spec}=m" >> .config
done
make defconfig >/dev/null
rm -rf build_dir/target-*/appdpi-*
find bin/packages -type f \( \
  -name "appdpi-[0-9]*.apk" -o \
  -name "appdpi-rulepack-[0-9]*.apk" -o \
  -name "appdpi-urlpack-[0-9]*.apk" -o \
  -name "luci-app-appdpi-[0-9]*.apk" -o \
  -name "luci-i18n-appdpi-zh-cn-[0-9]*.apk" \
\) -delete
make package/appdpi/appdpi-rulepack/clean package/appdpi/appdpi-urlpack/clean >/dev/null 2>&1 || true
make -j3 \
  package/appdpi/appdpi/compile \
  package/appdpi/appdpi-rulepack/compile \
  package/appdpi/appdpi-urlpack/compile \
  V=s \
  APPDPI_VERSION=2026.12.05 APPDPI_RELEASE=1 \
  APPDFI_SRC_DIR=/source/work/appdpi-source-lf \
  APPDFI_BUILD="$APPDPI_SHORT" \
  RULEPACK_PREBUILT=/source/work/appdpi-source-lf/rules/panabit.rulepack \
  URLPACK_PREBUILT=/source/work/appdpi-source-lf/rules/panabit.urlpack \
  SOURCE=package/appdpi
python3 - <<"PY"
from pathlib import Path
import hashlib, json, os, shutil

root = Path("bin/packages")
out = Path("/source/work/appdpi-private")
out.mkdir(exist_ok=True)
names = ["appdpi", "appdpi-rulepack", "appdpi-urlpack", "luci-app-appdpi", "luci-i18n-appdpi-zh-cn"]
for name in names:
    for old in list(out.glob(name + "-*.apk")):
        if old.name[len(name) + 1:][:1].isdigit():
            old.unlink()
manifest = {}
for name in names:
    matches = [p for p in root.rglob("*.apk") if p.name.startswith(name + "-") and p.name[len(name) + 1:][:1].isdigit()]
    assert len(matches) == 1, (name, [str(p) for p in matches])
    p = matches[0]
    dest = out / p.name
    shutil.copy2(p, dest)
    manifest[name] = {
        "file": dest.name,
        "bytes": dest.stat().st_size,
        "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
    }
Path("/source/out/appdpi-build.json").write_text(json.dumps({
    "source": os.environ["APPDPI_COMMIT"],
    "bpf_sha256": hashlib.sha256(Path("/source/work/appdpi-source-lf/src/bpf/appdpi_tc.o").read_bytes()).hexdigest(),
    "packages": manifest,
}, indent=2) + "\n")
print(json.dumps(manifest, indent=2))
PY
'
