"""Established charging boot vs upstream locked boot-control transactions."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib
import struct

HERE = Path(__file__).resolve().parent
TOP = HERE.parents[1]
spec = importlib.util.spec_from_file_location('charge_rearm', HERE / 'charge-mode.py')
charge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(charge)

class ChargingRearm(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for p in ['etc/e5', 'etc/e5linux', 'run/e5linux', 'proc', 'opt/e5']:
            (self.root/p).mkdir(parents=True, exist_ok=True)
        self.write('etc/e5/device-profile', 'e5\n')
        self.write('etc/e5linux/default-boot', 'linux\n')
        self.write('proc/cmdline', 'console=tty0\n')
        self.misc = self.root/'misc'
        self.misc.write_bytes(bytes(4096))
        self.write('run/e5linux/misc-dev', str(self.misc))
        self.blocks = {}
        for name, slot, states in [('misc-bc-slot-a.bin', b'_a', (0x9f,0)),
                                    ('misc-bc-slot-b-trial.bin', b'_b', (0x9e,0x2f))]:
            b=bytearray(32);b[:2]=slot;b[4:8]=b'BCAB';b[12],b[14]=states
            struct.pack_into('<I',b,28,zlib.crc32(b[:28]));self.blocks[name]=bytes(b)
            (self.root/'etc/e5linux'/name).write_bytes(b)
        self.original = self.misc.read_bytes()
        text=(TOP/'rootfs/overlay/opt/e5/e5-next-boot').read_text()
        for old in ['/etc/e5linux', '/run', '/proc/cmdline', '/dev/block/by-name/misc']:
            text=text.replace(old,str(self.root/old.lstrip('/')))
        self.helper=self.root/'opt/e5/e5-next-boot';self.helper.write_text(text);self.helper.chmod(0o755)
    def tearDown(self):self.temp.cleanup()
    def write(self,p,s):(self.root/p).write_text(s)
    def control(self):return self.misc.read_bytes()[2048:2080]
    def test_established_e5_rearms_with_real_upstream_helper(self):
        self.assertTrue(charge.rearm_charging_boot(self.root))
        self.assertEqual(self.control(),self.blocks['misc-bc-slot-b-trial.bin'])
        self.assertEqual((self.root/'etc/e5linux/default-boot').read_text(),'linux\n')
        self.assertFalse((self.root/'run/openwrt-boot-manual').exists())
    def test_android_default_is_never_promoted(self):
        self.write('etc/e5linux/default-boot','android\n')
        self.assertFalse(charge.rearm_charging_boot(self.root));self.assertEqual(self.misc.read_bytes(),self.original)
    def test_install_and_update_trials_keep_fallback(self):
        for marker in ['part-trial','sd-trial']:
            with self.subTest(marker=marker):
                p=self.root/'etc/e5'/marker;p.touch()
                self.assertFalse(charge.rearm_charging_boot(self.root));self.assertEqual(self.misc.read_bytes(),self.original);p.unlink()
    def test_one_shot_commandline_is_not_rearmed(self):
        for cmd in ['e5.openwrt=trial.img console=tty0','console=tty0 e5.openwrt=trial.img']:
            with self.subTest(cmd=cmd):
                self.write('proc/cmdline',cmd);self.assertFalse(charge.rearm_charging_boot(self.root));self.assertEqual(self.misc.read_bytes(),self.original)
    def test_other_models_are_unchanged(self):
        for model in ['t551m','e5wps','m8','']:
            with self.subTest(model=model):
                self.write('etc/e5/device-profile',model);self.assertFalse(charge.rearm_charging_boot(self.root))
        self.assertEqual(self.misc.read_bytes(),self.original)
    def test_missing_policy_is_a_recoverable_noop(self):
        (self.root/'etc/e5linux/default-boot').unlink();self.assertFalse(charge.rearm_charging_boot(self.root))
    def test_helper_failure_does_not_abort_charging_gate(self):
        with patch.object(charge.subprocess,'run',side_effect=subprocess.TimeoutExpired(['helper'],5)):
            self.assertFalse(charge.rearm_charging_boot(self.root))
    def test_explicit_android_selection_between_guard_and_helper_wins(self):
        actual=subprocess.run
        def run(command,**kwargs):
            actual([str(self.helper),'android'],check=True,capture_output=True)
            return actual(command,**kwargs)
        with patch.object(charge.subprocess,'run',side_effect=run):charge.rearm_charging_boot(self.root)
        self.assertEqual(self.control(),self.blocks['misc-bc-slot-a.bin'])
        self.assertEqual((self.root/'etc/e5linux/default-boot').read_text(),'android\n')
        self.assertTrue((self.root/'run/openwrt-boot-manual').exists())
    def test_locked_transaction_does_not_touch_misc(self):
        import fcntl
        with (self.root/'run/openwrt-default-boot.lock').open('w') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertFalse(charge.rearm_charging_boot(self.root))
        self.assertEqual(self.misc.read_bytes(),self.original)

if __name__=='__main__':unittest.main()
