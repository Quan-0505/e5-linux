#!/usr/bin/env python3
"""Stage only reproducible public software, then verify the generated E5 rootfs."""
import argparse
import hashlib
import json
import os
import struct
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

TOP = Path(__file__).resolve().parents[1]
BASE = TOP / 'openwrt/network-addons'
WORK = TOP / 'work/network-addons'
LOCK = json.loads((BASE / 'lock.json').read_text())

VARIANTS = {'standard', 'wps'}

def selected_variant(value=None):
    value = value or os.environ.get('E5_VARIANT', 'standard')
    if value not in VARIANTS:
        raise ValueError('E5_VARIANT must be standard or wps')
    return value

def sha(data):
    return hashlib.sha256(data).hexdigest()

def download_with_retry(urls, timeout=60, retries=3):
    if isinstance(urls, str):
        urls = [urls]
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; E5-Build/1.0)'}
    last_err = None
    for url in urls:
        req = urllib.request.Request(url, headers=headers)
        for attempt in range(1, retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as response:
                    return response.read()
            except (urllib.error.URLError, TimeoutError, OSError) as err:
                last_err = err
                print(f'Attempt {attempt}/{retries} failed for {url}: {err}', flush=True)
                if attempt < retries:
                    time.sleep(attempt * 2)
    raise last_err

def fetch(variant=None):
    variant = selected_variant(variant)
    WORK.mkdir(parents=True, exist_ok=True)
    archive = WORK / 'nodebaby.tgz'
    if not archive.exists() or sha(archive.read_bytes()) != LOCK['nodebaby_sha256']:
        # No authorization is needed for this public software download.
        urls = [
            'https://github.com/Quan-0505/e5-linux/releases/download/build-inputs/owjdxb_openwrt_arm64_4.3.5-734.tgz',
            LOCK['nodebaby_url'],
        ]
        archive.write_bytes(download_with_retry(urls))
    assert sha(archive.read_bytes()) == LOCK['nodebaby_sha256'], 'NodeBaby checksum mismatch'
    binary = (WORK / 'daed').read_bytes()
    assert binary[:4] == b'\x7fELF' and binary[4] == 2 and struct.unpack('<H', binary[18:20])[0] == 183, 'Rust daed must be ARM64 ELF'
    assert f"version=v{LOCK['rust_daed_version']}".encode() in binary, 'Wrong Rust daed version'
    metadata = {**LOCK, 'variant': variant, 'nodebaby_enabled': variant == 'standard',
                'rust_daed_binary_sha256': sha(binary), 'geo_sha256': {}}
    for name in ['geoip.dat', 'geosite.dat']:
        data = (WORK / name).read_bytes()
        assert len(data) > 100000 and not data.lstrip().startswith(b'<'), 'Invalid bundled public geodata'
        metadata['geo_sha256'][name] = sha(data)
    assert (WORK / 'web/index.html').is_file(), 'Rust DaedNext web UI missing'
    index_html = (WORK / 'web/index.html').read_text(encoding='utf-8')
    assert 'embed-luci.css' in index_html and 'embed-luci.js' in index_html, 'OpenWrt embed loader missing from web/index.html'
    for embed_asset in ('embed-luci.css', 'embed-luci.js'):
        asset_path = WORK / 'web' / embed_asset
        assert asset_path.is_file() and asset_path.stat().st_size > 0, f'Rust DaedNext {embed_asset} missing'
    metadata['nodebaby_software_files'] = [name for name, _, _ in nodebaby_files()]
    # The internal updater snapshots selected settings from the running image.
    # Preserve NodeBaby identity/state, but never restore the old Go daemon's
    # init script over the Rust service shipped in the new root filesystem.
    snapshot_excludes = metadata['nodebaby_software_files'] + [
        'etc/init.d/owjdxb',
        'etc/config/nodebaby',
        'usr/libexec/e5-nodebaby-guard',
        'usr/share/luci/menu.d/luci-app-nodebaby.json',
        'www/luci-static/resources/view/network-addons/nodebaby.js',
        'etc/init.d/daed',
    ]
    (WORK / 'software.list').write_text('\n'.join(snapshot_excludes) + '\n')
    (WORK / 'build.json').write_text(json.dumps(metadata, indent=2) + '\n')

def nodebaby_files():
    archive = WORK / 'nodebaby.tgz'
    assert sha(archive.read_bytes()) == LOCK['nodebaby_sha256']
    with tarfile.open(archive) as tar:
        for item in tar.getmembers():
            path = Path(item.name)
            assert path.parts and path.parts[0] == 'owjdxb' and not path.is_absolute() and '..' not in path.parts
            assert item.isdir() or item.isfile(), 'Unexpected link or special file in NodeBaby'
            if item.isfile():
                assert path.name not in {'.dmac', '.dmacv1', 'wing.db', 'daed.db'}, 'Device state in public payload'
                data = tar.extractfile(item).read()
                if path.as_posix() == 'owjdxb/start.sh':
                    assert data.count(b'    export SPECIAL_IFACE_NAME=lo') == 1
                    data = data.replace(b'    export SPECIAL_IFACE_NAME=lo\n', b'')
                mode = 0o755 if item.mode & 0o111 or path.suffix == '.sh' or path.name in {'owjdxb', 'NodeBabyLinkService', 'ownbsvman', 'owjdgjman'} else 0o644
                yield 'usr/local/' + path.as_posix(), data, mode

def payload(variant=None):
    variant = selected_variant(variant)
    metadata = json.loads((WORK / 'build.json').read_text())
    assert all(metadata[key] == value for key, value in LOCK.items()), 'Build metadata does not match source lock'
    assert metadata.get('variant', 'standard') == variant, 'Build metadata variant mismatch'
    nodebaby_enabled = variant == 'standard'
    assert metadata.get('nodebaby_enabled', True) == nodebaby_enabled, 'NodeBaby variant metadata mismatch'
    binary = (WORK / 'daed').read_bytes()
    assert sha(binary) == metadata['rust_daed_binary_sha256'], 'Rust daed changed after provenance recording'
    yield 'usr/bin/daed', binary, 0o755
    # Public data, never a user's config directory.
    for name in ['geoip.dat', 'geosite.dat']:
        data = (WORK / name).read_bytes()
        assert len(data) > 100000, 'Missing public geo data'
        assert sha(data) == metadata['geo_sha256'][name], 'Geo data changed after download'
        yield 'usr/share/daed/' + name, data, 0o644
    web = WORK / 'web'
    for path in sorted(web.rglob('*')):
        if path.is_file():
            yield 'usr/share/daed/web/' + path.relative_to(web).as_posix(), path.read_bytes(), 0o644
    if nodebaby_enabled:
        yield from nodebaby_files()
    for path in sorted((BASE / 'overlay').rglob('*')):
        if path.is_file():
            name = path.relative_to(BASE / 'overlay').as_posix()
            if variant == 'wps' and name in {
                    'etc/init.d/owjdxb',
                    'usr/libexec/e5-nodebaby-guard',
                    'usr/share/luci/menu.d/luci-app-nodebaby.json',
                    'www/luci-static/resources/view/network-addons/nodebaby.js'}:
                continue
            mode = 0o755 if name.startswith(('etc/init.d/', 'usr/libexec/')) else 0o644
            yield name, path.read_bytes(), mode
    yield 'etc/e5/network-addons.json', (WORK / 'build.json').read_bytes(), 0o644

def stage(root, variant=None):
    variant = selected_variant(variant)
    assert (root / 'sbin/init').exists(), 'Not an assembled OpenWrt root'
    for name, data, mode in payload(variant):
        dest = root / name
        assert not dest.is_symlink(), 'Refusing to follow rootfs symlink: ' + name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        dest.chmod(mode)
    stale_daed_view = root / 'www/luci-static/resources/view/network-addons/daed.js'
    if stale_daed_view.is_symlink() or stale_daed_view.is_file():
        stale_daed_view.unlink()
    if variant == 'wps':
        # The WPS image intentionally has no NodeBaby. Remove any stale files
        # from a reused base tree, while retaining their names in the snapshot
        # exclusion list so an update cannot restore old software from disk.
        for name, _, _ in nodebaby_files():
            path = root / name
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                import shutil
                shutil.rmtree(path)
        for name in ('etc/init.d/owjdxb', 'etc/rc.d/S97owjdxb',
                     'etc/config/nodebaby', 'usr/libexec/e5-nodebaby-guard',
                     'usr/share/luci/menu.d/luci-app-nodebaby.json',
                     'www/luci-static/resources/view/network-addons/nodebaby.js'):
            path = root / name
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                import shutil
                shutil.rmtree(path)
    marker = root / 'etc/e5/device-variant'
    if variant == 'wps':
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text('e5wps\n')
        marker.chmod(0o644)
    else:
        marker.unlink(missing_ok=True)
    services = [('daed', 95)]
    if variant == 'standard':
        services.append(('owjdxb', 97))
    for service, start in services:
        link = root / f'etc/rc.d/S{start}{service}'
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to('../init.d/' + service)
    for name in ['etc/daed-kdae', 'etc/daed']:
        path = root / name
        if path.exists():
            assert not any(path.iterdir()), 'Personal controller state must not be bundled'

def verify(archive, variant=None):
    variant = selected_variant(variant)
    with tarfile.open(archive) as tar:
        members = {item.name.removeprefix('./'): item for item in tar.getmembers()}
        assert 'sbin/init' in members and 'etc/openwrt_release' in members, 'Rootfs positive control missing'
        for name, data, mode in payload(variant):
            item = members[name]
            assert item.isfile() and sha(tar.extractfile(item).read()) == sha(data), 'Installed payload differs: ' + name
            assert item.mode & 0o777 == mode, 'Bad permissions: ' + name
        services = [('daed', 95)]
        if variant == 'standard':
            services.append(('owjdxb', 97))
        for service, start in services:
            item = members[f'etc/rc.d/S{start}{service}']
            assert item.issym() and item.linkname == '../init.d/' + service
        if variant == 'wps':
            metadata = json.loads(tar.extractfile(members['etc/e5/network-addons.json']).read())
            assert metadata.get('variant') == 'wps' and metadata.get('nodebaby_enabled') is False
            for name, _, _ in nodebaby_files():
                assert name not in members, 'NodeBaby software in E5-WPS image: ' + name
            for name in ('etc/init.d/owjdxb', 'etc/rc.d/S97owjdxb',
                         'etc/config/nodebaby', 'usr/libexec/e5-nodebaby-guard',
                         'usr/share/luci/menu.d/luci-app-nodebaby.json',
                         'www/luci-static/resources/view/network-addons/nodebaby.js'):
                assert name not in members, 'NodeBaby entry remains in E5-WPS image: ' + name
            assert members.get('etc/e5/device-variant'), 'E5-WPS variant marker missing'
            assert tar.extractfile(members['etc/e5/device-variant']).read().strip() == b'e5wps'
        for name in members:
            assert not name.startswith(('etc/daed/', 'etc/daed-kdae/')), 'Controller state found'
            assert Path(name).name not in {'wing.db', 'daed.db', '.dmac', '.dmacv1', 'id_rsa', 'id_ed25519'}, 'Private state found: ' + name
        for program in ['tc', 'ip']:
            assert any(prefix + program in members for prefix in ['usr/sbin/', 'sbin/', 'usr/bin/', 'bin/']), 'Missing networking dependency: ' + program
        assert 'usr/share/daed/web/index.html' in members, 'Missing Rust DaedNext UI'
        assert 'usr/share/daed/web/embed-luci.css' in members, 'Missing Rust DaedNext embed-luci.css'
        assert 'usr/share/daed/web/embed-luci.js' in members, 'Missing Rust DaedNext embed-luci.js'
        assert 'usr/share/luci/menu.d/luci-app-daed.json' in members, 'Missing LuCI daed menu'
        assert 'usr/share/rpcd/acl.d/luci-app-daed.json' in members, 'Missing LuCI daed ACL'
        assert 'www/luci-static/resources/view/daed/console.js' in members, 'Missing LuCI daed console view'
        assert 'www/luci-static/resources/view/network-addons/daed.js' not in members, 'Legacy LuCI daed view still present'
        daed_menu = json.loads(tar.extractfile(members['usr/share/luci/menu.d/luci-app-daed.json']).read().decode('utf-8'))
        expected_menu_keys = {
            'admin/status/daed',
            'admin/status/daed/overview',
            'admin/status/daed/log',
            'admin/status/daed/config',
            'admin/status/daed/dns',
            'admin/status/daed/routing',
            'admin/status/daed/group',
            'admin/status/daed/node',
            'admin/status/daed/subscription',
        }
        assert set(daed_menu) == expected_menu_keys, 'Unexpected LuCI daed menu keys'
        for key, entry in daed_menu.items():
            assert entry.get('action', {}).get('path') == 'daed/console', 'Unexpected LuCI daed view path: ' + key
            assert 'luci-mod-system-init' in entry.get('depends', {}).get('acl', []), 'Missing ACL dependency: ' + key
    cfg = (TOP / 'upstream/out-release/config').read_text()
    for option in ['NETKIT', 'VETH', 'BPF_SYSCALL', 'BPF_JIT', 'DEBUG_INFO_BTF', 'NET_CLS_ACT', 'NET_CLS_BPF', 'NET_SCH_INGRESS', 'NET_ACT_BPF', 'TUN']:
        assert f'CONFIG_{option}=y' in cfg.splitlines(), 'Required kernel capability dropped: ' + option
    suffix = ' without NodeBaby' if variant == 'wps' else ' with NodeBaby'
    print('Verified actual rootfs: Rust ARM64 daed, DaedNext UI,' + suffix + ', services, LuCI entries, dependencies, privacy, kernel capabilities')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--verify-archive', type=Path)
    parser.add_argument('--variant', choices=sorted(VARIANTS), default=None)
    args = parser.parse_args()
    if args.fetch:
        fetch(args.variant)
    if args.root:
        stage(args.root, args.variant)
    if args.verify_archive:
        verify(args.verify_archive, args.variant)
