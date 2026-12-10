"""Actual ARM64 compiled decoder packaging, with damaged/stale input rejection."""
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from recording_build import source_inputs,digest
spec=importlib.util.spec_from_file_location('recording_packager',ROOT/'scripts/prepare-recording-application.py')
packager=importlib.util.module_from_spec(spec);spec.loader.exec_module(packager)

@unittest.skipUnless(os.environ.get('DMR_RECORDING_BUILD_TEST')=='isolated' and platform.machine() in ('aarch64','arm64'),
                     'requires explicitly isolated ARM64 native compiler')
class RecordingPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiled=tempfile.TemporaryDirectory();cls.build=Path(cls.compiled.name)/'decoder'
        subprocess.run([sys.executable,'-B',str(ROOT/'scripts/build-recording-decoder.py'),'--output',str(cls.build)],check=True,capture_output=True)
        cls.inputs=source_inputs(ROOT)
    @classmethod
    def tearDownClass(cls):cls.compiled.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'project'
        for name,data in self.inputs.items():
            p=self.project/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        for name in packager.COMPONENT_FILES.values():
            p=self.project/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((ROOT/name).read_bytes())
        self.app=self.project/'dashboard/dmr_dashboard';self.app.mkdir(parents=True)
        for name in ('__init__.py','server.py','control.py','recording_audio.py','recording_component.py','recording_service.py','recording_config.py','recording-interface.json','recording-system-interface.json'):(self.app/name).write_bytes((ROOT/'dashboard/dmr_dashboard'/name).read_bytes())
        self.decoder=self.root/'build';self.decoder.mkdir()
        for name in ('libdmr-audio.so','build-result.json'):shutil.copyfile(self.build/name,self.decoder/name)
        self.output=self.root/'application'
    def tearDown(self):self.temp.cleanup()
    def prepare(self):return packager.prepare(self.project,self.decoder,self.output)
    def rejected(self):
        with self.assertRaises(ValueError):self.prepare()
        self.assertFalse(self.output.exists())
    def meta(self,change):
        p=self.decoder/'build-result.json';v=json.loads(p.read_text());change(v);p.write_text(json.dumps(v))
    def test_complete_source_license_and_actual_abi_load(self):
        result=self.prepare();self.assertFalse(result['installed']);self.assertFalse(result['recording_enabled'])
        for name,data in self.inputs.items():self.assertEqual((self.output/'vocoder/source'/name).read_bytes(),data)
        library=self.output/'vocoder/libdmr-audio.so';self.assertEqual(library.read_bytes(),(self.decoder/'libdmr-audio.so').read_bytes())
        self.assertEqual(ctypes.CDLL(str(library)).dmr_audio_abi(),1)
        for name,path in packager.COMPONENT_FILES.items():self.assertEqual((self.output/'recording-component'/name).read_bytes(),(ROOT/path).read_bytes())
        self.assertFalse((self.output/'.recording-build-incomplete').exists())
    def test_changed_adapter_or_license_rejected_before_output(self):
        for name in ('native/recording/decoder.c','vendor/mbelib/COPYRIGHT'):
            p=self.project/name;original=p.read_bytes();p.write_bytes(original+b'changed')
            self.rejected();p.write_bytes(original)
    def test_stale_build_abi_or_unprobed_build_rejected(self):
        for field,value in (('schema',0),('abi',2),('native_abi_probe',False),('architecture','x86_64')):
            original=(self.decoder/'build-result.json').read_bytes()
            self.meta(lambda v:v.update({field:value}));self.rejected()
            (self.decoder/'build-result.json').write_bytes(original)
    def test_modified_library_and_wrong_elf_even_with_updated_hash_rejected(self):
        p=self.decoder/'libdmr-audio.so';original=p.read_bytes();p.write_bytes(original+b'changed');self.rejected()
        data=bytearray(original);struct.pack_into('<H',data,18,62);p.write_bytes(data)
        self.meta(lambda v:v.update(sha256=digest(data)));self.rejected()
    def test_linked_source_or_decoder_directory_refused(self):
        p=self.project/'native/recording/decoder.c';p.unlink();p.symlink_to(ROOT/'native/recording/decoder.c');self.rejected()
    def test_missing_maintenance_interface_refused_before_output(self):
        (self.app/'recording-interface.json').unlink();self.rejected()
    def test_unknown_component_unit_refused_before_output(self):
        p=self.project/'deploy/systemd/dmr-recording.service';p.write_bytes(b'foreign unit')
        self.rejected()
    def test_local_recording_configuration_and_audio_never_enter_package(self):
        for name in ('recording.json','metadata.json','real-call.wav','real-call.ambe','capture.pcap','service.log'):
            path=self.app/name;path.write_bytes(b'synthetic private data must not be packaged')
            self.rejected();path.unlink()
    def test_existing_output_preserved(self):
        self.output.mkdir();sentinel=self.output/'user-data';sentinel.write_bytes(b'preserve')
        with self.assertRaises(FileExistsError):self.prepare()
        self.assertEqual(sentinel.read_bytes(),b'preserve')
    def test_generated_vocoder_and_application_link_refused(self):
        p=self.app/'linked.py';p.symlink_to(self.app/'server.py');self.rejected();p.unlink()
        p=self.app/'vocoder';p.mkdir();(p/'stale.so').write_bytes(b'stale');self.rejected()
    def test_partial_copy_keeps_unsigned_marker_and_never_reaches_signer(self):
        original=Path.open
        def full(path,*args,**kwargs):
            if str(path).endswith('vocoder/libdmr-audio.so') and args and args[0]=='xb':raise OSError('synthetic disk full')
            return original(path,*args,**kwargs)
        with mock.patch.object(Path,'open',full),self.assertRaises(OSError):self.prepare()
        self.assertTrue((self.output/'.recording-build-incomplete').is_file())
        from dmr_dashboard import update_bundle as bundles
        key=self.root/'synthetic.pem';key.write_bytes(b'synthetic invalid key, signer must not run');key.chmod(0o600)
        with mock.patch.object(bundles,'_openssl',side_effect=AssertionError('Do not invoke signer')):
            with self.assertRaises(bundles.BundleError):bundles.build_bundle(self.output,key,self.root/'unsigned.zip','0.0.0-test',1)
        self.assertFalse((self.root/'unsigned.zip').exists())
    def test_bundled_source_rebuilds_identical_native_library_offline(self):
        self.prepare();source=self.output/'vocoder/source';rebuilt=self.root/'rebuilt'
        subprocess.run([sys.executable,'-B',str(source/'scripts/build-recording-decoder.py'),'--output',str(rebuilt)],check=True,capture_output=True)
        self.assertEqual((rebuilt/'libdmr-audio.so').read_bytes(),(self.decoder/'libdmr-audio.so').read_bytes())
