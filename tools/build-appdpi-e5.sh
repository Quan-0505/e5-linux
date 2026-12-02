#!/bin/bash
# Build the reviewed AppDPI source with the same armsr toolchain as E5 userspace.
set -euo pipefail
TOP=$(cd "$(dirname "$0")/.." && pwd)
SRC=$TOP/work/appdpi-source-lf
[ "$(cat "$SRC/.source-commit")" = 27a22fc0237eccbc83febb4077a0b56e1da7526f ]
docker run --rm -e FORCE_UNSAFE_CONFIGURE=1 -v e5-openwrt-src:/build -v "$TOP:/source" unisoc-hostapd-build bash -euc '
cd /build/openwrt
test -f staging_dir/.e5-toolchain-ok
./scripts/feeds install libpcap luci-base
if [ -e package/appdpi ] || [ -L package/appdpi ]; then
 test -L package/appdpi && test "$(readlink package/appdpi)" = /source/work/appdpi-source-lf/openwrt
else
 ln -s /source/work/appdpi-source-lf/openwrt package/appdpi
fi
for spec in appdpi appdpi-rulepack luci-app-appdpi luci-i18n-appdpi-zh-cn; do
 grep -qx "CONFIG_PACKAGE_${spec}=m" .config || echo "CONFIG_PACKAGE_${spec}=m" >> .config
done
make defconfig >/dev/null
make -j3 package/appdpi/appdpi/compile package/appdpi/appdpi-rulepack/compile V=s APPDFI_SRC_DIR=/source/work/appdpi-source-lf APPDFI_BUILD=27a22fc RULEPACK_PREBUILT=/source/work/appdpi-source-lf/rules/panabit.rulepack SOURCE=package/appdpi
python3 - <<"PY"
from pathlib import Path
import hashlib,json,shutil
root=Path("bin/packages");out=Path("/source/work/appdpi-private");out.mkdir(exist_ok=True)
manifest={}
for name in ["appdpi","appdpi-rulepack","luci-app-appdpi","luci-i18n-appdpi-zh-cn"]:
 matches=[p for p in root.rglob("*.apk") if p.name.startswith(name+"-") and p.name[len(name)+1:][:1].isdigit()]
 assert len(matches)==1,(name,[str(p) for p in matches])
 p=matches[0];dest=out/p.name;shutil.copy2(p,dest)
 manifest[name]={"file":dest.name,"bytes":dest.stat().st_size,"sha256":hashlib.sha256(dest.read_bytes()).hexdigest()}
Path("/source/out/appdpi-build.json").write_text(json.dumps({"source":"27a22fc0237eccbc83febb4077a0b56e1da7526f","bpf_sha256":hashlib.sha256(Path("/source/work/appdpi-source-lf/src/bpf/appdpi_tc.o").read_bytes()).hexdigest(),"packages":manifest},indent=2))
print(json.dumps(manifest,indent=2))
PY
'
