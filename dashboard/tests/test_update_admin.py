"""Administrator update boundary: real signatures, simulated systemctl only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from dmr_dashboard import update_admin as admin
from dmr_dashboard.update_worker import MANAGED

class ServiceRunner:
    def __init__(self):self.calls=[];self.active={};self.fail_start=False;self.timeout_after_enqueue=False
    def __call__(self,args,**kwargs):
        self.calls.append(args)
        if args[1]=='show':
            state=self.active.get(args[2],'inactive')
            output='LoadState=loaded\nActiveState='+state+'\nResult=success\nJob='+('12' if state=='activating' else '0')+'\n'
            return subprocess.CompletedProcess(args,0,output)
        if args[1]=='start':
            if self.fail_start:raise subprocess.CalledProcessError(1,args,stderr='SYNTHETIC-PRIVATE-OUTPUT')
            self.active[args[-1]]='activating'
            if self.timeout_after_enqueue:raise subprocess.TimeoutExpired(args,5)
            return subprocess.CompletedProcess(args,0,'')
        raise AssertionError('Unexpected command')

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux administrator update fixtures')
class UpdateAdminTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_app_transaction import ApplicationTransactionTests
        ApplicationTransactionTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        from test_app_transaction import ApplicationTransactionTests
        ApplicationTransactionTests.setUp(self)
        self.runner=ServiceRunner();files={}
        for name in admin.RUNTIME:
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b'# SYNTHETIC FROZEN RUNTIME; NEVER EXECUTED\n')
            path.chmod(0o755 if name.endswith(('dmr-app-update','dmr-system-update')) else 0o644)
            files[name]=hashlib.sha256(path.read_bytes()).hexdigest()
        metadata=self.root/'usr/lib/dmr-updater/runtime.json'
        metadata.write_text(json.dumps({'schema':1,'application_self_update':False,'files_sha256':files}))
    def tearDown(self):self.temp.cleanup()
    def status(self):return admin.status(self.root,runner=self.runner)
    def queue(self,data=None):return admin.queue_install(self.root,data or {'staged_id':self.stage},runner=self.runner)
    def starts(self):return [call for call in self.runner.calls if call[1]=='start']
    def test_ready_status_is_sanitized_and_lists_staged_metadata(self):
        result=self.status();self.assertTrue(result['can_install'])
        self.assertEqual(result['staged'],[{'staged_id':self.stage,'version':'0.1.0-test','sequence':18}])
        output=json.dumps(result);self.assertNotIn('SYNTHETIC-PRIVATE',output);self.assertNotIn('files_sha256',output)
    def test_missing_or_changed_runtime_refuses_without_starting_service(self):
        (self.root/'usr/lib/dmr-updater/runtime.json').unlink()
        self.assertFalse(self.status()['runtime_ready']);self.assertFalse(self.runner.calls)
        with self.assertRaises(ValueError):self.queue()
        self.assertFalse(self.starts())
    def test_runtime_digest_and_executable_mode_are_checked(self):
        path=self.root/'usr/local/sbin/dmr-app-update';path.chmod(0o644)
        self.assertFalse(self.status()['runtime_ready']);path.chmod(0o755)
        path.write_bytes(b'CHANGED')
        with self.assertRaises(ValueError):self.queue()
        self.assertFalse(self.starts())
    def test_install_submission_uses_fixed_unit_and_persists_request(self):
        result=self.queue();self.assertTrue(result['accepted'])
        self.assertEqual(self.starts(),[['/usr/bin/systemctl','start','--no-block','dmr-app-update@'+self.stage+'.service']])
        self.assertEqual(json.loads((self.tx.base/'request.json').read_text())['staged_id'],self.stage)
        self.assertEqual(self.settings.read_bytes(),self.before)
        self.assertFalse((self.tx.base/'state.json').exists());self.assertFalse(self.tx.pending.exists())
    def test_queued_service_blocks_duplicate_submission(self):
        self.queue();self.assertEqual(self.status()['phase'],'queued')
        with self.assertRaises(ValueError):self.queue()
        self.assertEqual(len(self.starts()),1)
    def test_invalid_ids_and_extra_fields_cannot_become_unit_or_shell_input(self):
        for data in ({'staged_id':'../escape'},{'staged_id':'x;touch /tmp/x'},{'staged_id':True},{'staged_id':self.stage,'command':'anything'}):
            with self.subTest(data=data),self.assertRaises(ValueError):self.queue(data)
        self.assertFalse(self.runner.calls)
    def test_changed_original_archive_fails_signature_before_queue(self):
        (self.tx.base/'staging'/self.stage/'.archive.zip').write_bytes(b'INVALID SIGNED BUNDLE')
        self.assertEqual(len(self.status()['staged']),1)
        with self.assertRaises(ValueError):self.queue()
        self.assertFalse(self.starts());self.assertFalse((self.tx.base/'request.json').exists())
    def test_submission_failure_keeps_request_identity_and_hides_output(self):
        previous={'schema':1,'staged_id':'1'*32};path=self.tx.base/'request.json';path.write_text(json.dumps(previous))
        self.runner.fail_start=True
        with self.assertRaises(ValueError) as error:self.queue()
        self.assertNotIn('SYNTHETIC-PRIVATE-OUTPUT',str(error.exception))
        self.assertEqual(json.loads(path.read_text()),{'schema':1,'staged_id':self.stage})
        self.assertEqual(self.settings.read_bytes(),self.before)
    def test_durable_job_blocks_install_and_corrupt_job_reports_recovery(self):
        record={'schema':1,'id':'2'*32,'stage_id':self.stage,'transaction_id':None,'snapshot_id':None,'sequence':18,'version':'0.1.0-test','original':{unit:True for unit in MANAGED}}
        job=self.tx.base/'job.json';job.write_text(json.dumps(record))
        self.assertEqual(self.status()['phase'],'preparing');self.assertFalse(self.status()['can_install'])
        with self.assertRaises(OSError):self.queue()
        job.write_text('{"PRIVATE":"SYNTHETIC-PRIVATE-JOURNAL"}')
        result=self.status();self.assertEqual(result['state'],'recovery_required')
        self.assertNotIn('SYNTHETIC-PRIVATE',json.dumps(result));self.assertFalse(self.starts())
    def test_result_is_allowlisted_and_matches_requested_release(self):
        (self.tx.base/'request.json').write_text(json.dumps({'schema':1,'staged_id':self.stage}))
        (self.tx.base/'last-result.json').write_text(json.dumps({'schema':1,'ok':True,'installed':True,'staged_id':self.stage,'version':'0.1.0-test','PRIVATE':'SYNTHETIC-PRIVATE-RESULT'}))
        result=self.status();self.assertEqual(result['state'],'succeeded')
        self.assertNotIn('PRIVATE',json.dumps(result));self.assertTrue(result['can_install'])
    def test_timeout_after_enqueue_retains_identity_and_prevents_duplicate(self):
        self.runner.timeout_after_enqueue=True
        with self.assertRaises(ValueError):self.queue()
        self.assertEqual(json.loads((self.tx.base/'request.json').read_text())['staged_id'],self.stage)
        self.assertFalse(self.status()['can_install']);self.assertEqual(self.status()['phase'],'queued')
        self.assertEqual(len(self.starts()),1)

    def test_missing_service_is_distinct_from_a_corrupt_maintenance_journal(self):
        class MissingService:
            def __call__(self,args,**kwargs):
                return subprocess.CompletedProcess(args,0,'LoadState=not-found\nActiveState=inactive\nJob=0\n')
        result=admin.status(self.root,runner=MissingService())
        self.assertEqual(result['state'],'unavailable');self.assertFalse(result['can_install'])
        self.assertFalse(result['service_ready'])

    def test_real_systemd_empty_job_property_is_idle(self):
        original=self.runner.__call__
        def empty_job(args,**kwargs):
            result=original(args,**kwargs)
            result.stdout=result.stdout.replace('Job=0','Job=')
            return result
        result=admin.status(self.root,runner=empty_job)
        self.assertTrue(result['service_ready']);self.assertTrue(result['can_install'])

    def test_missing_or_malformed_job_property_is_not_treated_as_idle(self):
        for field in ('','Job=invalid\n'):
            def malformed(args,**kwargs):
                return subprocess.CompletedProcess(args,0,'LoadState=loaded\nActiveState=inactive\nResult=success\n'+field)
            with self.subTest(field=field):
                result=admin.status(self.root,runner=malformed)
                self.assertFalse(result['service_ready']);self.assertFalse(result['can_install'])

    def test_fixture_root_cannot_implicitly_use_real_systemctl(self):
        with self.assertRaises(ValueError):admin.queue_install(self.root,{'staged_id':self.stage})

    def channel(self):
        path=self.root/'etc/dmr-updates/channel.json'
        key_id=json.loads((path.parent/'bootstrap.json').read_text())['key_id']
        path.write_text(json.dumps({'schema':1,'product':admin.bundles.PRODUCT,'name':'preview','key_id':key_id,'bundle_url':'https://updates.invalid/SYNTHETIC-PRIVATE-URL.zip'}))
    def test_channel_queue_uses_fixed_unit_and_blocks_install_while_downloading(self):
        self.channel();self.assertTrue(self.status()['can_fetch'])
        self.assertTrue(admin.queue_fetch(self.root,{},runner=self.runner)['accepted'])
        self.assertEqual(self.starts(),[['/usr/bin/systemctl','start','--no-block','dmr-app-fetch.service']])
        result=self.status();self.assertEqual(result['fetch_state'],'downloading');self.assertFalse(result['can_install']);self.assertFalse(result['can_fetch'])
        self.assertNotIn('PRIVATE',json.dumps(result))
        with self.assertRaises(ValueError):self.queue()
        with self.assertRaises(ValueError):admin.queue_fetch(self.root,{},runner=self.runner)
    def test_fetch_rejects_url_arguments_missing_channel_and_busy_install(self):
        with self.assertRaises(ValueError):admin.queue_fetch(self.root,{},runner=self.runner)
        self.channel()
        with self.assertRaises(ValueError):admin.queue_fetch(self.root,{'url':'https://arbitrary.invalid'},runner=self.runner)
        self.queue()
        with self.assertRaises(ValueError):admin.queue_fetch(self.root,{},runner=self.runner)
    def test_fetch_result_is_filtered_and_does_not_prove_current_payload_integrity(self):
        self.channel();path=self.tx.base/'fetch-result.json'
        path.write_text(json.dumps({'schema':1,'ok':True,'staged_id':self.stage,'version':'0.1.0-test','sequence':18}))
        self.assertTrue(self.status()['fetch_result']['ok'])
        path.write_text(json.dumps({'schema':1,'ok':False,'url':'SYNTHETIC-PRIVATE-URL'}))
        result=self.status();self.assertFalse(result['fetch_ready']);self.assertNotIn('PRIVATE',json.dumps(result))
