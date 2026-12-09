"""Application-directory transaction layer; caller owns service maintenance.

No service commands or configuration/database migrations are executed here.
A coordinator must provide quiescence and health checks; this is not a live CLI.
"""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from .maintenance import configuration_lock
from . import update_bundle as bundles


class TransactionError(ValueError):
    pass


def _identifier(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{32}',value):
        raise TransactionError('Invalid transaction identifier')
    return value


def _atomic_json(path,value):
    fd,name=tempfile.mkstemp(prefix='.transaction-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as output:
            output.write(json.dumps(value,sort_keys=True).encode()+b'\n');output.flush();os.fsync(output.fileno())
        os.replace(name,path);bundles._sync_directory(path.parent)
    finally:
        if os.path.exists(name):os.unlink(name)


class ApplicationTransaction:
    def __init__(self,root,quiescent):
        self.root=bundles._device_root(root)
        if not callable(quiescent):raise TransactionError('A service quiescence check is required')
        self.quiescent=quiescent
        self.parent=bundles._under(self.root,'opt/dmr-dashboard')
        self.base=bundles._under(self.root,'var/lib/dmr-updates')
        self.pending=self.base/'pending.json'
        self.target=self.parent/'dmr_dashboard'

    @contextmanager
    def _locks(self,configuration=True):
        with configuration_lock(self.root/'run/lock/dmr-updates.lock'):
            if configuration:
                with configuration_lock(self.root/'run/lock/dmr-remote.lock'), configuration_lock(self.root/'run/lock/dmr-config.lock'):
                    yield
            else:yield

    def _quiet(self):
        if self.quiescent() is not True:
            raise TransactionError('Application services must be quiescent before changing directories')

    def _paths(self,record):
        identifier=_identifier(record['id'])
        return (self.parent/('.candidate-'+identifier),self.parent/('.previous-'+identifier),self.parent/('.failed-'+identifier))

    def _directory(self,path):
        if not path.is_dir() or path.is_symlink():raise TransactionError('Application directory is missing or linked')
        info=path.stat()
        if info.st_uid!=os.geteuid() or info.st_mode&0o022:raise TransactionError('Application directory ownership is unsafe')

    def _marker(self,path):
        self._directory(path)
        marker=path/'.dmr-update-id'
        if not os.path.lexists(marker):return None
        data=bundles._read_regular(marker,64,trusted=True)
        try:return _identifier(data.decode().strip())
        except (UnicodeError,ValueError):raise TransactionError('Invalid application marker') from None

    def _read_record(self,identifier=None):
        value=bundles._json(bundles._read_regular(self.pending,2*1024*1024,trusted=True))
        if not isinstance(value,dict) or set(value)!={'schema','id','stage_id','snapshot_id','phase','archive_sha256','manifest'} or type(value['schema']) is not int or value['schema']!=1:
            raise TransactionError('Invalid transaction journal')
        for key in ('id','stage_id','snapshot_id'):_identifier(value[key])
        if identifier is not None and value['id']!=_identifier(identifier):raise TransactionError('Transaction identifier differs')
        if value['phase'] not in ('prepared','activated','committed') or not isinstance(value['archive_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['archive_sha256']):raise TransactionError('Invalid transaction journal fields')
        manifest=value['manifest']
        if not isinstance(manifest,dict) or not bundles._integer(manifest.get('sequence')) or manifest['sequence']<1 or not isinstance(manifest.get('key_id'),str) or not re.fullmatch('[0-9a-f]{64}',manifest['key_id']):raise TransactionError('Invalid recorded manifest')
        bundles._manifest(json.dumps(manifest).encode(),manifest['key_id'],manifest['sequence']-1)
        return value

    def _save_record(self,record):
        _atomic_json(self.pending,record)

    def _clear_pending(self):
        self.pending.unlink();bundles._sync_directory(self.base)

    def _verified_stage(self,stage_id):
        stage_id=_identifier(stage_id)
        path=bundles._under(self.root,'var/lib/dmr-updates/staging/'+stage_id+'/.archive.zip')
        key,key_id,floor=bundles._load_trust(self.root)
        verified=bundles.verify_bundle(path,key,floor)
        if verified.manifest['key_id']!=key_id:raise TransactionError('Trust changed during verification')
        from .device_profile import require_compatible
        require_compatible(verified.profile,self.root)
        if (self.target/'native/MMDVM-Host').exists() and not (verified.profile or {}).get('components'):
            raise TransactionError('Software update must retain the installed native components')
        return verified

    def _same_release(self,record):
        verified=self._verified_stage(record['stage_id'])
        if verified.archive_sha256!=record['archive_sha256'] or verified.manifest!=record['manifest']:
            raise TransactionError('Prepared release changed')
        return verified

    def _check_tree(self,path,record):
        if self._marker(path)!=record['id']:raise TransactionError('Application marker differs')
        expected={str(PurePosixPath(name).relative_to('dmr_dashboard')):entry for name,entry in record['manifest']['files'].items()}
        seen=set()
        for file in path.rglob('*'):
            if file.is_symlink():raise TransactionError('Application link refused')
            if file.is_dir():continue
            relative=file.relative_to(path)
            if file.name=='.dmr-update-id' or '__pycache__' in relative.parts or file.suffix=='.pyc':continue
            name=relative.as_posix()
            if name not in expected:raise TransactionError('Unexpected application file')
            content=bundles._read_regular(file,bundles.MAX_FILE,trusted=True)
            if len(content)!=expected[name]['bytes'] or hashlib.sha256(content).hexdigest()!=expected[name]['sha256']:raise TransactionError('Application digest differs')
            seen.add(name)
        if seen!=set(expected):raise TransactionError('Application files are missing')

    def prepare(self,stage_id,snapshot_id):
        with self._locks():
            self._quiet()
            if os.path.lexists(self.pending):raise TransactionError('Recover the existing application transaction first')
            self._directory(self.parent);self._directory(self.target)
            snapshot_id=_identifier(snapshot_id)
            archive=bundles._under(self.root,'var/backups/dmr-updates/'+snapshot_id+'/snapshot.tar.gz')
            info=archive.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o077:raise TransactionError('A private configuration snapshot is required')
            verified=self._verified_stage(stage_id)
            identifier=uuid.uuid4().hex
            record={'schema':1,'id':identifier,'stage_id':stage_id,'snapshot_id':snapshot_id,'phase':'prepared','archive_sha256':verified.archive_sha256,'manifest':verified.manifest}
            candidate,previous,failed=self._paths(record)
            candidate.mkdir(mode=0o700)
            try:
                with zipfile.ZipFile(io.BytesIO(verified._archive)) as package:
                    for name in verified.manifest['files']:
                        relative=PurePosixPath(name).relative_to('dmr_dashboard')
                        path=candidate/str(relative);path.parent.mkdir(parents=True,exist_ok=True)
                        directory=path.parent
                        while directory!=candidate:directory.chmod(0o755);directory=directory.parent
                        content=package.read('payload/'+name)
                        if path.suffix=='.py':
                            try:compile(content,str(relative),'exec')
                            except (SyntaxError,ValueError):raise TransactionError('Candidate Python syntax is incompatible') from None
                        mode=0o755 if name in ('dmr_dashboard/native/MMDVM-Host','dmr_dashboard/native/DMRGateway') else 0o644
                        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,mode)
                        with os.fdopen(fd,'wb') as output:
                            output.write(content);os.fchmod(output.fileno(),mode);output.flush();os.fsync(output.fileno())
                marker=candidate/'.dmr-update-id';fd=os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as output:output.write((identifier+'\n').encode());output.flush();os.fsync(output.fileno())
                candidate.chmod(0o755)
                for directory in sorted((p for p in candidate.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):bundles._sync_directory(directory)
                bundles._sync_directory(candidate);bundles._sync_directory(self.parent)
                self._check_tree(candidate,record)
                self._save_record(record)
            except BaseException:
                # A journal written just before an I/O error must retain its tree.
                if not os.path.lexists(self.pending) and candidate.is_dir() and not candidate.is_symlink() and candidate.parent.resolve()==self.parent.resolve():shutil.rmtree(candidate)
                raise
            return {'ok':True,'transaction_id':identifier,'prepared':True,'activated':False,'configuration_modified':False}

    def activate(self,identifier):
        with self._locks():
            self._quiet();record=self._read_record(identifier)
            if record['phase']!='prepared':raise TransactionError('Transaction is not prepared')
            self._same_release(record)
            candidate,previous,failed=self._paths(record)
            self._check_tree(candidate,record);self._directory(self.target)
            if os.path.lexists(previous):raise TransactionError('Previous program directory already exists')
            self.target.rename(previous);bundles._sync_directory(self.parent)
            candidate.rename(self.target);bundles._sync_directory(self.parent)
            record['phase']='activated';self._save_record(record)
            return {'ok':True,'transaction_id':record['id'],'activated':True,'committed':False,'configuration_modified':False}

    def commit(self,identifier,health_check):
        if not callable(health_check):raise TransactionError('A health check is required')
        # Do not hold the config lock while a health probe calls the controller.
        with self._locks(configuration=False):
            record=self._read_record(identifier)
            if record['phase']!='activated':raise TransactionError('Transaction is not activated')
            if health_check(record['manifest']['version']) is not True:raise TransactionError('Candidate health check failed')
            with self._locks():
                record=self._read_record(identifier);self._same_release(record)
                self._check_tree(self.target,record)
                _atomic_json(self.base/'state.json',{'schema':1,'highest_sequence':record['manifest']['sequence']})
                record['phase']='committed';self._save_record(record);self._clear_pending()
            return {'ok':True,'transaction_id':record['id'],'committed':True,'sequence':record['manifest']['sequence'],'configuration_modified':False,'services_managed_by_caller':True}

    def rollback(self,identifier):
        with self._locks():
            self._quiet();record=self._read_record(identifier)
            if record['phase']=='committed':raise TransactionError('Committed transactions use recovery, not manual rollback')
            return self._restore_old(record)

    def _restore_old(self,record):
        candidate,previous,failed=self._paths(record)
        if os.path.lexists(previous):
            self._directory(previous)
            if os.path.lexists(self.target):
                if self._marker(self.target)!=record['id']:raise TransactionError('Unknown program directory blocks recovery')
                if os.path.lexists(failed):raise TransactionError('Failed program directory already exists')
                self.target.rename(failed);bundles._sync_directory(self.parent)
            previous.rename(self.target);bundles._sync_directory(self.parent)
        else:
            if not os.path.lexists(self.target) or self._marker(self.target)==record['id']:raise TransactionError('Previous program directory is unavailable')
        self._clear_pending()
        return {'ok':True,'recovered':True,'restored_previous_program':True,'configuration_modified':False,'sequence_state_rolled_back':False,'services_managed_by_caller':True}

    def recover(self):
        with self._locks():
            self._quiet()
            if not os.path.lexists(self.pending):return {'ok':True,'recovered':False}
            record=self._read_record()
            if record['phase']=='committed':
                state=bundles._json(bundles._read_regular(self.base/'state.json',65536,trusted=True))
                if isinstance(state,dict) and type(state.get('schema')) is int and state['schema']==1 and bundles._integer(state.get('highest_sequence')) and state['highest_sequence']>=record['manifest']['sequence']:
                    self._check_tree(self.target,record);self._clear_pending()
                    return {'ok':True,'recovered':True,'kept_committed_program':True,'configuration_modified':False,'services_managed_by_caller':True}
            return self._restore_old(record)
