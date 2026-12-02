#!/usr/bin/env python3
"""Record release sources/time, then verify a flash bundle before publication."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import runpy
import struct
import tarfile
import time
import zipfile

TOP = Path(__file__).resolve().parents[1]
UTC8 = timezone(timedelta(hours=8))
RELEASE = TOP / 'out/release'
BLOCK_SOURCES = ('block-mount.Dockerfile', 'build-block-mount.sh',
                 'build-block-mount-inner.sh', 'block-probe-guard.h',
                 'patches/fstools-probe-device-types.patch')
ANDROID_CONTROL_FILES = frozenset({'OpenWrt-Tools.apk','docs/GUI-BUILD-android.json','docs/ANDROID-INSTALLER.md'})


def verify_bundle_android_scope(members):
    """Reject the standalone Android control installer from E5 firmware ZIPs."""
    included=ANDROID_CONTROL_FILES.intersection(members)
    if included:
        raise ValueError('Android control installer must not be in an E5 firmware bundle: '+', '.join(sorted(included)))


def block_build_id():
    # Same ordered input bytes as build-block-mount.sh's cache stamp.
    return hashlib.sha256(b''.join((TOP / 'openwrt' / name).read_bytes()
                                   for name in BLOCK_SOURCES)).hexdigest()


def digest(stream):
    result = hashlib.sha256()
    while data := stream.read(1 << 20):
        result.update(data)
    return result.hexdigest()


def file_digest(path):
    with path.open('rb') as stream:
        return digest(stream)


def e5_shortcut_overlay_hashes():
    """Return exact hashes for the E5 keypad overlay applied after screen staging."""
    relative = ('settings.uc', 'api.uc', 'www/app.js', 'www/mobile.js')
    generated = screen_overlay_sources()
    patcher = Path(__file__).resolve().with_name('patch-e5-daed-shortcut.py')
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name in relative:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(generated[name], encoding='utf-8', newline='\n')
        subprocess.run([sys.executable, str(patcher), str(root)],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return {'usr/share/e5-infoscreen/' + name: file_digest(root / name) for name in relative}


def screen_overlay_sources():
    return runpy.run_path(str(TOP / 'devices/common/infoscreen/stage.py'))['sources']()


def revision(path):
    return subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True).strip()


def outputs(values):
    target = os.environ.get('GITHUB_OUTPUT')
    if target:
        with open(target, 'a') as stream:
            for name, value in values.items():
                stream.write(f'{name}={value}\n')


def prepare():
    epoch = int(time.time())
    started = datetime.fromtimestamp(epoch, UTC8)
    stamp = started.strftime('%Y%m%d-%H%M%S')
    ver = os.environ.get('E5_WRT_VER', '25.12.6')
    if not re.fullmatch(r'\d+\.\d+\.\d+', ver):
        raise ValueError('invalid OpenWrt version')
    variant = os.environ.get('E5_VARIANT', 'standard')
    if variant not in {'standard', 'wps'}:
        raise ValueError('invalid E5 device variant')
    sources = {name: {'repository': repo, 'revision': revision(path)} for name, repo, path in [
        ('e5-linux', os.environ.get('E5_SOURCE_REPOSITORY', 'sprd-linux-devs/e5-linux'), TOP),
        ('kernel', 'sprd-linux-devs/linux', TOP / 'linux-lts-e5'),
        ('infoscreen', 'Enceka/infoscreen', TOP / 'ci/infoscreen'),
        ('plugins', 'Enceka/infoscreen-plugins', TOP / 'ci/infoscreen-plugins'),
    ]}
    RELEASE.mkdir(parents=True, exist_ok=True)
    info = {'build_epoch': epoch, 'build_started_at': started.isoformat(timespec='seconds'),
            'variant': variant,
            'timestamp': stamp, 'openwrt_version': ver, 'sources': sources,
            'kernel_policy': json.loads((RELEASE / 'kernel-policy.json').read_text()) if (RELEASE / 'kernel-policy.json').is_file() else None,
            'bootstrap_sha256': os.environ.get('E5_CI_INPUTS_SHA256'),
            'run_url': os.environ.get('E5_RUN_URL'),
            'release_repository': os.environ.get('GITHUB_REPOSITORY'),
            'release_revision': os.environ.get('GITHUB_SHA')}
    (RELEASE / 'build.json').write_text(json.dumps(info, indent=2) + '\n')
    env = os.environ.get('GITHUB_ENV')
    if env:
        with open(env, 'a') as stream:
            stream.write(f'E5_BUILD_EPOCH={epoch}\n')
            stream.write('KBUILD_BUILD_TIMESTAMP=' + started.strftime('%a %b %d %H:%M:%S %z %Y') + '\n')
    tag_variant = '-e5wps' if variant == 'wps' else ''
    outputs({'timestamp': stamp, 'release_tag': f'build-{stamp}-{sources["e5-linux"]["revision"][:7]}{tag_variant}'})
    print(info['build_started_at'])


def screen_native_hashes():
    native=runpy.run_path(str(TOP/'devices/common/build-screen-native.py'))
    return {'usr/libexec/'+name:file_digest(path) for name,path in native['build']().items()}


def audit_root(info):
    expected = {}
    for source, root, relative, prefix in [
        ('openwrt-common', TOP, 'openwrt/overlay', ''),
        ('infoscreen', TOP / 'ci/infoscreen', 'root', ''),
        ('plugins', TOP / 'ci/infoscreen-plugins', 'plugins/phone', 'etc/e5-infoscreen/plugins/phone/'),
    ]:
        files = subprocess.check_output(['git', '-C', str(root), 'ls-files', relative], text=True).splitlines()
        for item in files:
            if (root / item).is_symlink():
                continue
            tail = Path(item).relative_to(relative).as_posix()
            # rc/config may change during assembly; verify runtime backend/UI files.
            if source != 'plugins' and not tail.startswith(('usr/', 'www/')):
                continue
            if tail == 'usr/share/luci/menu.d/luci-app-e5-sms.json' or tail.startswith('www/luci-static/resources/view/e5-sms/'):
                continue  # shared/ui-cleanup.py retires this legacy SMS view
            if source == 'openwrt-common' and tail == 'usr/libexec/e5-sysupgrade':
                # build-rootfs.sh installs this safety guard at /sbin/sysupgrade.
                tail = 'sbin/sysupgrade'
            expected[prefix + tail] = file_digest(root / item)
    # The Daed info-screen launcher is maintained in this repository (rather
    # than the upstream plugin-store submodule) and copied into the rootfs.
    daed_plugin = TOP / 'openwrt/infoscreen-plugins/daed'
    if daed_plugin.is_dir():
        for item in sorted(daed_plugin.rglob('*')):
            if item.is_symlink() or not item.is_file():
                continue
            expected['etc/e5-infoscreen/plugins/daed/' + item.relative_to(daed_plugin).as_posix()] = file_digest(item)
        expected['www/e5-daed-login/index.html'] = file_digest(daed_plugin / 'phone-login.html')
        expected['www/cgi-bin/e5-daed-pair'] = file_digest(daed_plugin / 'pair-cgi.py')
    # These shared startup files are copied from the Debian overlay, rather
    # than openwrt/overlay. Verify the selective cold-start adapter as well.
    for name in ('vendor-start.sh', 'e5-modem-coldboot', 'e5-next-boot'):
        expected['opt/e5/' + name] = file_digest(TOP / 'rootfs/overlay/opt/e5' / name)
    expected['etc/init.d/e5-boot-ok'] = file_digest(TOP/'openwrt/overlay/etc/init.d/e5-boot-ok')
    helper = TOP / 'out/modem-loader/modem-loader-patch'
    receipt = json.loads(helper.with_suffix('.build.json').read_text())
    if (receipt['inputs']['source'] != file_digest(TOP/'openwrt/src/modem-loader-patch.c') or
            receipt['inputs']['builder'] != file_digest(TOP/'devices/common/build-modem-loader.py') or
            receipt['binary'] != file_digest(helper)):
        raise ValueError('Loader recognizer build receipt differs from current sources')
    expected['opt/e5/modem-loader-patch'] = receipt['binary']
    expected['etc/e5/block-mount.build-id'] = hashlib.sha256((block_build_id() + '\n').encode()).hexdigest()
    # E5 applies a repository-maintained keypad patch after copying upstream
    # info-screen sources into the image. Verify the patched files byte-for-byte.
    for name, content in screen_overlay_sources().items():
        expected['usr/share/e5-infoscreen/' + name] = hashlib.sha256(content.replace('\r\n', '\n').encode()).hexdigest()
    shared = TOP / 'devices/common/infoscreen'
    for source, target in [('base/session', 'usr/libexec/e5-infoscreen/session'),
                           ('base/service', 'etc/init.d/e5-infoscreen'),
                           ('base/update', 'usr/libexec/e5-infoscreen/update'),
                           ('base/plugin', 'usr/libexec/e5-infoscreen/plugin')]:
        expected[target] = hashlib.sha256((shared / source).read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    for source in (shared / 'phone').iterdir():
        if source.is_file():
            expected['etc/e5-infoscreen/plugins/phone/' + source.name] = hashlib.sha256(source.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    expected.update(e5_shortcut_overlay_hashes())
    # Shared screen staging replaces the legacy Python launchers with current
    # ARM64 binaries. The builder validates source inputs and cached ELF hashes.
    expected.update(screen_native_hashes())
    wifi_id = runpy.run_path(str(TOP / 'openwrt/wifi-sae-state.py'))['build_id']()
    expected['etc/e5/wifi-sae.build-id'] = hashlib.sha256((wifi_id + '\n').encode()).hexdigest()
    iwinfo_id = runpy.run_path(str(TOP / 'openwrt/iwinfo-ap-scan-state.py'))['build_id']()
    expected['etc/e5/iwinfo-ap-scan.build-id'] = hashlib.sha256((iwinfo_id + '\n').encode()).hexdigest()
    expected['lib/netifd/hostapd-unisoc.sh'] = file_digest(TOP / 'openwrt/hostapd-unisoc.sh')
    expected['usr/share/ucode/wifi/unisoc-sae.uc'] = file_digest(TOP / 'openwrt/hostapd-unisoc.uc')
    found, versions, modules = {}, {}, set()
    required_exec = {'etc/init.d/e5-boot-ok', 'etc/init.d/e5-infoscreen', 'usr/libexec/e5-infoscreen/session',
                     'usr/libexec/e5-infoscreen/plugin', 'usr/libexec/e5-infoscreen/update'}
    executable = set()
    rootfs = TOP / 'work/openwrt' / f'e5-openwrt-{info["openwrt_version"]}-generic-rootfs.tar.gz'
    if not rootfs.is_file():
        raise ValueError(f'root filesystem archive was not built: {rootfs}; inspect bundle-build.log for the original failure')
    forbidden = re.compile(r'^(?:lib/firmware/(?:wcnmodem|gnssmodem|l_agdsp|wifi_board|sprd/)|'
                           r'opt/e5/android/.+|etc/e5/install\.conf|etc/dropbear/dropbear_.+_host_key|etc/ssh/ssh_host_)')
    wanted = {'etc/e5/device-profile', 'usr/share/e5-infoscreen/VERSION', 'etc/e5-infoscreen/plugins/phone/manifest.json',
              'etc/e5-infoscreen/plugins/daed/manifest.json',
              'www/e5-daed-login/index.html', 'www/cgi-bin/e5-daed-pair',
              'etc/e5/build-time', 'etc/machine-id', 'usr/bin/openssl', 'etc/e5/feature-port.json',
              'sbin/block', 'lib/libblkid-tiny.so', 'etc/init.d/fstab'}
    wanted.add('etc/e5/device-variant')
    with tarfile.open(rootfs, 'r|gz') as archive:
        for entry in archive:
            name = entry.name.removeprefix('./')
            if name in required_exec and entry.isfile() and entry.mode & 0o111:
                executable.add(name)
            if forbidden.match(name):
                raise ValueError('device-specific file in generic image: ' + name)
            if name.startswith('lib/modules/') and entry.isfile() and name.endswith('.ko'):
                modules.add(name.split('/')[2])
            if entry.isfile() and (name in expected or name in wanted):
                stream = archive.extractfile(entry)
                if name in wanted:
                    data = stream.read()
                    versions[name] = data
                    found[name] = hashlib.sha256(data).hexdigest()
                else:
                    found[name] = digest(stream)
    if required_exec - executable:
        raise ValueError('required startup/screen scripts are not executable: ' + ', '.join(sorted(required_exec - executable)))
    if 'etc/e5/feature-port.json' in versions:
        # Feature staging deliberately rewrites vendor-start to preserve the
        # isolated NV loops. Reproduce that exact transformation for the gate.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('etc/init.d', 'etc/rc.d', 'opt/e5'):
                (root / name).mkdir(parents=True, exist_ok=True)
            vendor = root / 'opt/e5/vendor-start.sh'
            vendor.write_bytes((TOP / 'rootfs/overlay/opt/e5/vendor-start.sh').read_bytes())
            runpy.run_path(str(TOP / 'devices/e5/stage.py'))['stage_nv'](root)
            expected['opt/e5/vendor-start.sh'] = file_digest(vendor)
    missing = set(expected) - set(found)
    different = [name for name in expected if name in found and expected[name] != found[name]]
    if missing or different:
        raise ValueError(f'root source mismatch: missing={sorted(missing)}, changed={different}')
    for name in ('sbin/block', 'lib/libblkid-tiny.so', 'etc/init.d/fstab'):
        if not versions.get(name):
            raise ValueError('guarded block-mount payload missing: ' + name)
    kernel_out = Path(os.environ.get('E5_UPSTREAM_OUT', TOP / 'upstream/out-release'))
    kernel = (kernel_out / 'kernel.release').read_text().strip()
    if modules != {kernel}:
        raise ValueError('root modules do not all match the release kernel')
    if int(versions['etc/e5/build-time']) != info['build_epoch']:
        raise ValueError('root image build time differs from CI compile start')
    if 'usr/bin/openssl' not in versions:
        raise ValueError('OpenWrt image is missing openssl-util (/usr/bin/openssl)')
    if versions.get('etc/e5/device-profile', b'').strip() != b'e5':
        raise ValueError('root filesystem is missing the required E5 device-profile marker')
    variant_marker = versions.get('etc/e5/device-variant', b'').strip()
    if info.get('variant', 'standard') == 'wps' and variant_marker != b'e5wps':
        raise ValueError('WPS root filesystem variant marker missing or invalid')
    if info.get('variant', 'standard') == 'standard' and variant_marker:
        raise ValueError('standard E5 root filesystem carries a WPS marker')
    if versions.get('etc/machine-id', b'').strip():
        raise ValueError('generic image has a machine ID')
    info.update({'kernel_release': kernel, 'infoscreen_version': versions['usr/share/e5-infoscreen/VERSION'].decode().strip(),
                 'phone_version': json.loads(versions['etc/e5-infoscreen/plugins/phone/manifest.json'])['version'],
                 'daed_screen_app_version': json.loads(versions['etc/e5-infoscreen/plugins/daed/manifest.json'])['version']})


def internal_update_sources():
    return {
        'scripts/tools/e5-update.py': TOP / 'tools/e5-update.py',
        'files/nv-persistence.py': TOP / 'openwrt/luci-app-t551m/root/usr/lib/e5/nv_persistence.py',
        'files/device-stage-part-update.sh': TOP / 'openwrt/device-stage-part-update.sh',
        'files/device-flash-boot.sh': TOP / 'openwrt/device-flash-boot.sh',
        'files/e5-network-addons-snapshot': TOP / 'openwrt/network-addons/overlay/usr/libexec/e5-network-addons-snapshot',
    }


def verify_internal_update(members, boot):
    update = boot.get('part_update', {})
    if update.get('version') != 1 or update.get('script_sha256') != file_digest(TOP / 'boot/part-update.sh'):
        raise ValueError('missing or stale internal-partition boot updater')
    for name, source in internal_update_sources().items():
        if members.get(name) != file_digest(source):
            raise ValueError('internal update helper missing or stale: ' + name)
    if not members.get('files/network-addons-software.list'):
        raise ValueError('missing internal update software exclusion list')


def magisk_module_sources():
    return {
        **{p.name: p for p in (TOP / 'magisk/e5-linux-switch').iterdir() if p.name != 'bootctl.c'},
        'README.md': TOP / 'magisk/README.md',
        'sd-registry.sh': TOP / 'rootfs/overlay/opt/e5/e5-sd-registry',
        'bootchain.sh': TOP / 'tools/android-bootchain.sh',
    }


def verify():
    info = json.loads((RELEASE / 'build.json').read_text())
    audit_root(info)
    # Ensure nobody advanced one of the checkouts during the build.
    for name, path in [('e5-linux', TOP), ('kernel', TOP / 'linux-lts-e5'),
                       ('infoscreen', TOP / 'ci/infoscreen'), ('plugins', TOP / 'ci/infoscreen-plugins')]:
        if revision(path) != info['sources'][name]['revision']:
            raise ValueError('source revision changed: ' + name)
    suffix = '-e5wps' if info.get('variant', 'standard') == 'wps' else ''
    glob = f'e5-openwrt-flash-{info["openwrt_version"]}-mainline-{info["timestamp"]}-*{suffix}.tar.gz'
    candidates = list((TOP / 'out/openwrt').glob(glob))
    if len(candidates) != 1:
        raise ValueError('expected exactly one completed bundle for this build timestamp')
    tarpath = candidates[0]
    stem = tarpath.name.removesuffix('.tar.gz')
    zipath = tarpath.with_name(stem + '.zip')
    members, data = {}, {}
    with tarfile.open(tarpath, 'r|gz') as archive:
        for entry in archive:
            if not entry.isfile():
                continue
            if not entry.name.startswith(stem + '/'):
                raise ValueError('unexpected archive root')
            name = entry.name[len(stem) + 1:]
            if name in members:
                raise ValueError('duplicate bundle member: ' + name)
            stream = archive.extractfile(entry)
            if name in ('SHA256SUMS', 'files/SHA256SUMS', 'files/VERSION', 'files/boot.json',
                        'files/device-profile.json', 'files/tf-install.env',
                        'customize.sh', 'START-HERE.md'):
                content = stream.read()
                data[name] = content
                members[name] = hashlib.sha256(content).hexdigest()
            else:
                members[name] = digest(stream)
    listed = {}
    verify_bundle_android_scope(members)
    sums = 'files/SHA256SUMS' if 'files/SHA256SUMS' in data else 'SHA256SUMS'
    for line in data[sums].decode().splitlines():
        checksum, name = line.split(None, 1)
        listed[name] = checksum
    expected_members = {name: checksum for name, checksum in members.items() if name != sums}
    if listed != expected_members:
        raise ValueError('bundle SHA256SUMS mismatch')
    for name, path in [('files/boot.img', TOP / 'work/boot-linux-slotb-bundle-mainline.img'),
                       ('files/android-bootchain.sh', TOP / 'tools/android-bootchain.sh'),
                       ('OpenWrt-Installer.py', TOP / 'openwrt/bundle/flash.py'),
                       ('files/openwrt.ext4.gz', TOP / 'out/openwrt' / f'e5-openwrt-{info["openwrt_version"]}-generic.ext4.gz')]:
        if members[name] != file_digest(path):
            raise ValueError('bundle uses a different build output: ' + name)
    boot = json.loads(data['files/boot.json'])
    profile_manifest = json.loads(data['files/device-profile.json'])
    expected_profile = {'profile': 'e5', 'android_models': ['E5']}
    if info.get('variant', 'standard') == 'wps':
        expected_profile['variant'] = 'wps'
    if profile_manifest != expected_profile:
        raise ValueError('bundle device variant mismatch')
    tf_values = dict(line.split('=', 1) for line in data['files/tf-install.env'].decode().splitlines())
    if tf_values.get('VARIANT', 'standard') != info.get('variant', 'standard'):
        raise ValueError('installer variant mismatch')
    if info.get('variant', 'standard') == 'wps':
        if b"abort 'E5-WPS" not in data['customize.sh']:
            raise ValueError('Magisk TF installation is not blocked for E5-WPS')
        if '不要在 Magisk 中安装' not in data['START-HERE.md'].decode():
            raise ValueError('E5-WPS package instructions are missing the internal-update warning')
    verify_internal_update(members, boot)
    if boot['overlay_files'] or boot['sha256'] != members['files/boot.img']:
        raise ValueError('boot image contains an overlay or mismatches its manifest')
    version = data['files/VERSION'].decode()
    if info['build_started_at'] not in version or info['kernel_release'] not in version:
        raise ValueError('bundle version/time mismatch')
    with zipfile.ZipFile(zipath) as archive:
        if archive.testzip() is not None:
            raise ValueError('ZIP CRC check failed')
        prefix = '' if 'module.prop' in archive.namelist() else stem + '/'
        if set(archive.namelist()) != {prefix + name for name in members}:
            raise ValueError('ZIP and tar file lists differ')
        for name, checksum in members.items():
            with archive.open(prefix + name) as stream:
                if digest(stream) != checksum:
                    raise ValueError('ZIP differs from tar: ' + name)
    modules = list((TOP / 'out/magisk').glob(f'e5-linux-switch-*-{info["timestamp"]}.zip'))
    if len(modules) != 1:
        raise ValueError('expected one completed Magisk module for the build timestamp')
    module_path = modules[0]
    with zipfile.ZipFile(module_path) as module:
        expected = {name: path.read_bytes() for name, path in magisk_module_sources().items()}
        if set(module.namelist()) != set(expected) | {'e5-bootctl'} or module.testzip() is not None:
            raise ValueError('Magisk module member or CRC mismatch')
        for name, content in expected.items():
            if module.read(name) != content:
                raise ValueError('Magisk module source mismatch: ' + name)
        helper = module.read('e5-bootctl')
        if helper[:5] != b'\x7fELF\x02' or struct.unpack_from('<H', helper, 18)[0] != 183:
            raise ValueError('Magisk boot control helper is not arm64 ELF')
    info['assets'] = {}
    for path in (tarpath, zipath, module_path):
        checksum = file_digest(path)
        info['assets'][path.name] = {'sha256': checksum, 'bytes': path.stat().st_size}
        destination = RELEASE / path.name
        os.link(path, destination)
    (RELEASE / 'SHA256SUMS').write_text(''.join(f'{item["sha256"]}  {name}\n' for name, item in info['assets'].items()))
    (RELEASE / 'build.json').write_text(json.dumps(info, indent=2) + '\n')
    refs = '\n'.join(f'- {name}: `{item["repository"]}@{item["revision"]}`' for name, item in info['sources'].items())
    install_instructions = (
        '此 E5-WPS 固件包仅用于已运行 OpenWrt 的 E5-WPS，通过内部 e5root 更新入口保留设置升级；'
        '不要用于普通 E5，也不要用 TF 安装器安装。\n\n'
        if info.get('variant', 'standard') == 'wps' else
        '完整固件 ZIP 可在 Android Magisk 内安装到 TF 卡（清空整卡），'
        '也可解压后运行 `OpenWrt-Installer.exe` 或 `launchers/start-installer.sh`。'
        '详细使用指南在包内顶层 `START-HERE.md`，已安装系统用更新入口保留设置。\n\n')
    (RELEASE / 'release-notes.md').write_text(
        f'编译时间（UTC+8）：**{info["build_started_at"]}**\n\n'
        f'OpenWrt {info["openwrt_version"]} · 内核 `{info["kernel_release"]}` · '
        f'信息屏 {info["infoscreen_version"]} · 电话插件 {info["phone_version"]}\n\n'
        + ('E5-WPS 内置存储更新包：保留 Rust DAED，移除节点小宝，并由更新器校验 WPS 变体。\n\n'
           if info.get('variant', 'standard') == 'wps' else '')
        + install_instructions
        + '另附的小型 e5-linux-switch Magisk ZIP 仅用于手动切回已安装的 Linux，不负责首次部署。\n\n'
        + '镜像不含设备固件和 Android vendor 运行库；安装器从目标设备提取。'
        + 'CI 已验证文件和模块一致性，硬件实测仍需在 E5 上进行。\n\n'
        f'源码版本：\n\n{refs}\n\n[构建记录]({info.get("run_url")})\n')
    title_prefix = 'E5-WPS OpenWrt ' if info.get('variant', 'standard') == 'wps' else 'E5 OpenWrt '
    outputs({'bundle_name': stem, 'release_title': title_prefix + info['build_started_at']})
    print('Verified release:', stem)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'verify'])
    args = parser.parse_args()
    try:
        (prepare if args.command == 'prepare' else verify)()
    except (ValueError, KeyError) as error:
        parser.exit(1, 'Release check: ' + str(error) + '\n')
