"""Independent strict hardware/userspace admission with synthetic file fixtures."""
import copy
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import runtime_device as device

@unittest.skipUnless(os.name=='posix','Requires Linux file ownership and symlink semantics')
class RuntimeDeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.files={'etc/dmr-headless-image':b'fixture','sys/firmware/devicetree/base/compatible':b'raspberrypi,5-model-b\0brcm,bcm2712\0','sys/firmware/devicetree/base/model':b'Raspberry Pi 5 Model B Rev 1.0\0','etc/os-release':b'ID=debian\nVERSION_ID="13"\n','usr/bin/dpkg':b'fixture'}
        header=bytearray(64);header[:7]=b'\x7fELF\x02\x01\x01';struct.pack_into('<HH',header,16,3,183);self.files['usr/bin/python3.13']=bytes(header)
        for name,data in self.files.items():
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);path.chmod(0o644)
        (self.root/'usr/bin/dpkg').chmod(0o755)
        self.target={'targets':[{'compatible':'raspberrypi,5-model-b','architecture':'arm64','os_id':'debian','os_major':'13'}]}
    def tearDown(self):self.tmp.cleanup()
    def runner(self,args,**kwargs):
        self.assertEqual(args,[str(self.root/'usr/bin/dpkg'),'--print-architecture'])
        self.assertTrue(kwargs['check']);self.assertEqual(kwargs['timeout'],5)
        return subprocess.CompletedProcess(args,0,'arm64\n','')
    def probe(self,**kwargs):return device.probe(self.root,runner=kwargs.pop('runner',self.runner),kernel_arch=kwargs.pop('kernel_arch','aarch64'),pointer_bytes=kwargs.pop('pointer_bytes',8),executable=kwargs.pop('executable',self.root/'usr/bin/python3.13'),**kwargs)
    def test_actual_profile_inputs_match_signed_target(self):
        info=self.probe();device.require_target(self.target,info)
        self.assertEqual(info['os_major'],'13');self.assertEqual(info['architecture'],'arm64')
    def test_64_bit_kernel_never_substitutes_for_32_bit_userspace(self):
        for args in ({'pointer_bytes':4},{'kernel_arch':'x86_64'}):
            with self.subTest(args=args),self.assertRaises(device.DeviceError):self.probe(**args)
        with self.assertRaises(device.DeviceError):self.probe(runner=lambda *a,**k:subprocess.CompletedProcess(a,0,'armhf\n',''))
    def test_elf_machine_class_endian_and_type_are_checked(self):
        path=self.root/'usr/bin/python3.13'
        for index,data in ((4,b'\x01'),(5,b'\x02'),(16,b'\x01\x00'),(18,b'\x3e\x00')):
            raw=bytearray(self.files['usr/bin/python3.13']);raw[index:index+len(data)]=data;path.write_bytes(raw)
            with self.subTest(index=index),self.assertRaises(device.DeviceError):self.probe()
    def test_os_major_board_and_architecture_mismatch_are_rejected(self):
        info=self.probe()
        for field,value in (('compatible','raspberrypi,4-model-b'),('os_major','14'),('architecture','armhf'),('os_id','ubuntu')):
            target=copy.deepcopy(self.target);target['targets'][0][field]=value
            with self.subTest(field=field),self.assertRaises(device.DeviceError):device.require_target(target,info)
    def test_expected_os_release_alias_and_minor_version_are_supported(self):
        path=self.root/'etc/os-release';path.unlink();other=self.root/'usr/lib/os-release';other.parent.mkdir();other.write_bytes(b'ID=debian\nVERSION_ID="13.1"\n');path.symlink_to('../usr/lib/os-release')
        self.assertEqual(self.probe()['os_major'],'13')
        path.unlink();path.symlink_to('/etc/os-release')
        with self.assertRaises(device.DeviceError):self.probe()
    def test_incomplete_duplicate_or_shell_os_identity_is_refused(self):
        path=self.root/'etc/os-release'
        for raw in (b'ID=debian\n',b'ID=debian\nID=ubuntu\nVERSION_ID=13\n',b'ID=$(id)\nVERSION_ID=13\n',b'ID=debian\nVERSION_ID=rolling\n'):
            path.write_bytes(raw)
            with self.subTest(raw=raw),self.assertRaises(device.DeviceError):self.probe()
    def test_device_tree_must_be_bounded_well_formed_and_unique(self):
        path=self.root/'sys/firmware/devicetree/base/compatible'
        for raw in (b'',b'raspberrypi,5-model-b',b'a\0a\0',b'a\0\0',b'a'*4097,b'\xff\0'):
            path.write_bytes(raw)
            with self.subTest(raw=raw[:16]),self.assertRaises(ValueError):self.probe()
    def test_foreign_writable_symlink_and_missing_identity_paths_are_refused(self):
        path=self.root/'sys/firmware/devicetree/base/model';path.chmod(0o666)
        with self.assertRaises(device.DeviceError):self.probe()
        path.unlink();path.symlink_to('missing')
        with self.assertRaises(device.DeviceError):self.probe()
        with self.assertRaises(device.DeviceError):self.probe(executable=Path('/bin/python3'))

if __name__=='__main__':unittest.main()
