"""Adapt only the known schema-1 laboratory failure, with independent user proof."""
import hashlib,json,os,sqlite3,sys
from pathlib import Path

def prepare(root,original):
    root=Path(root);original=Path(original)
    if not (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_RUNTIME_VM_TEST')=='isolated'
            and all(p.resolve()!=Path('/') and not p.is_symlink() and os.path.ismount(p) for p in (root,original))
            and root.resolve()!=original.resolve()
            and all((p/'etc/dmr-runtime-migration-selftest-image').is_file() and 'Protocol=null' in (p/'etc/mmdvm-dmr/Host.ini').read_text() for p in (root,original))):raise ValueError('Explicitly mounted disposable recovery and immutable original roots required')
    sys.path.insert(0,'/project/scripts')
    from runtime_store import RuntimeStore
    from runtime_lifecycle import RuntimeLifecycle
    known='70863d2de5376212efb0b0fdb621074dd25d58e77846e77839e9a294e5c33412'
    assert hashlib.sha256((root/'usr/local/lib/dmr-runtime-migration/runtime_lifecycle.py').read_bytes()).hexdigest()==known
    store=RuntimeStore(root);life=RuntimeLifecycle(store);state=store.state();current=store.inspect();old=life.load()
    assert old['schema']==1 and state['floor']==1 and state['job'] is None and state['rollback'] is not None
    assert current['identity']==state['rollback']['after'] and current['metadata']['runtime_release']['sequence']==1
    now=life.fingerprints();auth='var/lib/dmr-dashboard/auth.sqlite'
    assert {k for k in set(now)|set(old['protected']) if now.get(k)!=old['protected'].get(k)}=={auth}
    assert all(now[auth][k]==old['protected'][auth][k] for k in ('uid','gid','mode'))
    # A read-only original image is independent evidence, never a current-value
    # acceptance switch. The lab has no network or external account writers.
    baseline=RuntimeLifecycle(RuntimeStore(original))
    baseline_missing=not (original/auth).exists()
    if baseline_missing:
        db=sqlite3.connect(':memory:')
        try:
            db.deserialize((root/auth).read_bytes())
            assert db.execute('SELECT COUNT(*) FROM users').fetchone()==(0,)
        finally:db.close()
    else:assert baseline.accounts()==life.accounts()
    # Preserve the actual DB byte-for-byte; only enrich the experiment's old
    # management journal after proving user/salt/password equality.
    before=(root/auth).read_bytes()
    old.update(schema=2,phase='resuming',auth_users_sha256=life.accounts());life.save(old)
    assert (root/auth).read_bytes()==before
    result={'known_lab_schema1_to_schema2':True,'independent_account_baseline_verified':True,'original_auth_missing_and_current_users_empty':baseline_missing,'auth_database_bytes_unchanged':True,'runtime_floor_unchanged':store.state()['floor']==1,'runtime_job_unchanged':store.state()['job'] is None,'original_failure_chain_modified':False}
    (root/'usr/local/lib/dmr-runtime-fixture/legacy-journal-adaptation.json').write_text(json.dumps(result)+'\n')
    Path('/results/legacy-journal-adaptation.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))

if __name__=='__main__':prepare(Path(sys.argv[1]),Path(sys.argv[2]))