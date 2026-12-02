#!/usr/bin/env bash
# Build only the firmware's generic ARM64 daemon from the reviewed Rust lock.
# Uses the same source preparation, patch verification and flags as rust-daed's
# scripts/build-release.sh; desktop x86 packages are outside this E5 build.
set -euo pipefail
TOP=$(cd "$(dirname "$0")/.." && pwd)
cd "$TOP"
RUST=$TOP/rust-daed
OUT=${E5_RUST_OUTPUT:?Set an isolated Rust build output}
python3 - "$TOP" "$RUST" <<'PY'
import json,subprocess,sys
from pathlib import Path
root,rust=map(Path,sys.argv[1:]);lock=json.loads((root/'openwrt/network-addons/lock.json').read_text())
assert subprocess.check_output(['git','-C',str(rust),'rev-parse','HEAD'],text=True).strip()==lock['rust_daed_revision']
PY
mkdir -p "$OUT"
if [ ! -d "$OUT/ui" ]; then
 python3 "$RUST/scripts/prepare-sources.py" "$OUT/ui"
else
 python3 - "$RUST" "$OUT/ui" <<'CHECK'
import hashlib,json,subprocess,sys
from pathlib import Path
repo,ui=map(Path,sys.argv[1:]);lock=json.loads((repo/'source/upstream.json').read_text())
for name,path in [('ui',ui),('core',ui/'DaeNext')]:
 assert subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD'],text=True).strip()==lock[name]['revision'],name
expected=set()
for patch,key,extra in [('sticky-ip-full.patch','sticky_patch_sha256',[]),('sipa-rawip.patch','sipa_rawip_patch_sha256',['--unidiff-zero']),('bpf-lpm-enomem-retry.patch','bpf_lpm_patch_sha256',[])]:
 p=repo/'patches'/patch
 assert hashlib.sha256(p.read_bytes()).hexdigest()==lock[key]
 subprocess.run(['git','-C',str(ui/'DaeNext'),'apply','--reverse','--check',*extra,str(p)],check=True)
 stats=subprocess.check_output(['git','apply','--numstat',str(p)],text=True)
 expected.update(line.split('\t',2)[2] for line in stats.splitlines())
changed=set(subprocess.check_output(['git','-C',str(ui/'DaeNext'),'diff','--name-only','HEAD'],text=True).splitlines())
changed.update(subprocess.check_output(['git','-C',str(ui/'DaeNext'),'ls-files','--others','--exclude-standard'],text=True).splitlines())
assert (ui/'DaeNext/crates/dae-outbound-core/src/sticky.rs').read_text().replace('\r\n','\n')==(repo/'source/sticky.rs').read_text().replace('\r\n','\n')
assert changed==expected,(changed,expected)
assert not subprocess.check_output(['git','-C',str(ui),'diff','--name-only','HEAD'],text=True).strip()
print('Verified reusable pinned UI/core and all applied source patches')
CHECK
fi
pnpm --dir "$OUT/ui" install --frozen-lockfile
pnpm --dir "$OUT/ui" build --filter daed
pnpm --dir "$OUT/ui" --filter daed check-types
mkdir -p "$TOP/work/network-addons/web"
cp -a "$OUT/ui/apps/web/dist/." "$TOP/work/network-addons/web/"
cd "$OUT/ui/DaeNext"
release_toolchain=$(rustup show active-toolchain | awk '{print $1}')
rustup target add --toolchain "$release_toolchain" aarch64-unknown-linux-gnu
cargo fetch --locked
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-3}
export CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1
export DAE_DAEMON_VERSION="daed rust-native product version=v3.2.2 ui=76ad4577501b core=d0c477e62617+sticky+sipa-rawip+bpf-lpm-retry features=native-ebpf,jemalloc,boringssl profile=release,lto-off"
export RUSTFLAGS='-C target-feature=+crt-static -C target-cpu=generic'
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER=aarch64-linux-gnu-gcc
export CC_aarch64_unknown_linux_gnu=aarch64-linux-gnu-gcc
export CXX_aarch64_unknown_linux_gnu=aarch64-linux-gnu-g++
export AR_aarch64_unknown_linux_gnu=aarch64-linux-gnu-ar
cargo build --locked --release -p dae-daemon --bin daed --target aarch64-unknown-linux-gnu
install -m 0755 "$CARGO_TARGET_DIR/aarch64-unknown-linux-gnu/release/daed" "$TOP/work/network-addons/daed"
for kind in geoip geosite; do
 curl -fLsS --connect-timeout 15 --max-time 120 --retry 2 "https://cdn.jsdelivr.net/gh/Loyalsoldier/v2ray-rules-dat@release/$kind.dat" -o "$TOP/work/network-addons/$kind.dat" || \
 curl -fLsS --connect-timeout 15 --max-time 120 --retry 2 "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download/$kind.dat" -o "$TOP/work/network-addons/$kind.dat"
done
file "$TOP/work/network-addons/daed"
! readelf -l "$TOP/work/network-addons/daed" | grep -q INTERP
python3 "$TOP/tools/stage-network-addons.py" --fetch --variant standard
