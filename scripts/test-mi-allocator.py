#!/usr/bin/env python3
"""Offline actual MI journal concurrency/crash/failure tests; no Host or radio."""
import argparse,concurrent.futures,hashlib,hmac,json,os,platform,struct,subprocess,tempfile
from datetime import datetime,timezone
from pathlib import Path
P=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.unlink(missing_ok=True)
assert {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'},'Requires Docker --network none'
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp);binary=root/'allocator';shim=root/'faults.so'
 subprocess.run(['g++','-std=c++17','-O2','-pthread','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fno-sanitize-recover=undefined',
  '-I'+str(P/'native/rf-privacy'),str(P/'native/rf-privacy/MiAllocator.cpp'),str(P/'scripts/test-fixtures/mi-allocator-cli.cpp'),'-lcrypto','-o',str(binary)],check=True)
 subprocess.run(['gcc','-shared','-fPIC','-Wall','-Wextra','-Werror',str(P/'scripts/test-fixtures/mi-journal-faults.c'),'-ldl','-o',str(shim)],check=True)
 def advance(seed,n):return int(subprocess.check_output([str(binary),'advance',str(seed),str(n)],text=True))
 def reserve(path,n=7,key_xor=0,fault=None,crash=False):
  env=dict(os.environ)
  if fault:env.update(LD_PRELOAD=str(shim),**fault)
  r=subprocess.run([str(binary),str(path),str(n),'reserve',str(key_xor)],env=env,text=True,capture_output=True,timeout=20)
  if crash:
   assert r.returncode==86,(r.returncode,r.stdout,r.stderr);return None
  assert r.returncode==0,r.stderr
  result=json.loads(r.stdout)
  if result['ok']:assert result['last_position_allowed'] and not result['past_end_allowed'] and result['capacity']==n
  else:assert (result['mi'],result['capacity'],result['offset'])==(0,0,0)
  return result
 period=2**32-1
 assert advance(1,period)==1
 for prime in (3,5,17,257,65537):assert advance(1,period//prime)!=1
 # Compare word jump to a separate direct step implementation on small positions.
 def direct(seed,n):
  for _ in range(n*32):seed=((seed<<1)&0xffffffff)|((seed&0x80200003).bit_count()&1)
  return seed
 for seed in (1,0x12345678,0xcd6554e0):
  for n in (0,1,2,31,501):assert advance(seed,n)==direct(seed,n)
 path=root/'concurrent'
 first=reserve(path,17);assert first['ok'] and first['offset']==0
 second=reserve(path,31);assert second['offset']==17 and second['mi']==advance(first['mi'],17)
 # Fresh execs share stable flock inode and the authenticated journal.
 with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
  batches=list(pool.map(lambda _:reserve(path,7),range(24)))
 ordered=sorted(batches,key=lambda r:r['offset']);assert all(r['ok'] for r in ordered)
 assert [r['offset'] for r in ordered]==list(range(48,48+24*7,7))
 assert all(r['mi']==advance(first['mi'],r['offset']) for r in ordered)
 expected=48+24*7
 for invalid in (0,8193,0xffffffff):assert not reserve(path,invalid)['ok']
 other=reserve(path,5,1);assert other['ok'] and other['offset']==0
 resumed=reserve(path,9);assert resumed['offset']==expected
 threaded=json.loads(subprocess.check_output([str(binary),'threads',str(path),'3'],text=True))
 ordered_threads=sorted(threaded,key=lambda r:r['offset'])
 assert all(r['ok'] for r in ordered_threads)
 assert [r['offset'] for r in ordered_threads]==list(range(expected+9,expected+9+24*3,3))
 assert all(r['mi']==advance(first['mi'],r['offset']) for r in ordered_threads)
 for f in path.iterdir():
  if f.is_file():
   data=f.read_bytes();assert bytes(range(32)) not in data and bytes([1])+bytes(range(1,32)) not in data
 assert (path.stat().st_mode&0o777)==0o700
 assert all((f.stat().st_mode&0o777)==0o600 for f in path.iterdir() if f.is_file())
 # Initial-journal crashes at every fsync and after rename, before any result is released.
 for point in range(1,6):
  q=root/('initial-crash-'+str(point));reserve(q,11,fault={'DMR_MI_TEST_CRASH_SYNC':str(point)},crash=True)
  after=reserve(q,5);assert after['ok'] and after['offset'] in (0,11)
 for point in range(1,6):
  q=root/('existing-crash-'+str(point));base=reserve(q,11)
  reserve(q,13,fault={'DMR_MI_TEST_CRASH_SYNC':str(point)},crash=True)
  after=reserve(q,5);assert after['ok'] and after['offset'] in (11,24)
  assert after['mi']==advance(base['mi'],after['offset'])
 q=root/'rename-crash';base=reserve(q,11)
 reserve(q,13,fault={'DMR_MI_TEST_CRASH_RENAME':'1'},crash=True)
 after=reserve(q,5);assert after['offset']==24 and after['mi']==advance(base['mi'],24)
 # Fsync failures never release a position, even if rename has already advanced state.
 for initial in (False,True):
  for point in range(1,6):
   q=root/('sync-error-'+str(initial)+'-'+str(point));start=0 if initial else 11
   if not initial:assert reserve(q,start)['ok']
   failed=reserve(q,13,fault={'DMR_MI_TEST_FAIL_SYNC':str(point)});assert not failed['ok']
   after=reserve(q,5);assert after['ok'] and after['offset'] in (start,start+13)
 for name,env in [('disk-full',{'DMR_MI_TEST_FAIL_WRITE':'1'}),('rng-failed',{'DMR_MI_TEST_FAIL_RANDOM':'1'}),('rng-zero',{'DMR_MI_TEST_ZERO_RANDOM':'1'})]:
  q=root/name;assert not reserve(q,7,fault=env)['ok'];assert reserve(q,7)['ok']
 # A colliding orphan name must never be removed by failed O_EXCL creation.
 q=root/'temp-collision';assert reserve(q,7)['ok'];state=next(q.glob('*.state'))
 before=state.read_bytes();orphan=q/(state.stem+'.tmp.'+'0'*32);orphan.write_bytes(b'orphan-must-remain');orphan.chmod(0o600)
 assert not reserve(q,7,fault={'DMR_MI_TEST_ZERO_RANDOM':'1'})['ok']
 assert orphan.read_bytes()==b'orphan-must-remain' and state.read_bytes()==before
 assert reserve(q,7)['offset']==7
 # Established journal deletion, corruption, hardlinks, and symlinks fail closed.
 for kind in ('missing','truncated','bad-mac','bad-mode','symlink','hardlink','lock-truncated','lock-symlink','cross-key'):
  q=root/('tamper-'+kind);assert reserve(q,7)['ok'];state=next(q.glob('*.state'));lock=next(q.glob('*.lock'))
  sentinel=root/('sentinel-'+kind);sentinel.write_bytes(b'outside-unchanged')
  if kind=='missing':state.unlink()
  elif kind=='truncated':state.write_bytes(state.read_bytes()[:12])
  elif kind=='bad-mac':
   data=bytearray(state.read_bytes());data[19]^=1;state.write_bytes(data)
  elif kind=='bad-mode':state.chmod(0o644)
  elif kind=='symlink':state.unlink();state.symlink_to(sentinel)
  elif kind=='hardlink':os.link(state,root/'state-hardlink')
  elif kind=='lock-truncated':lock.write_bytes(b'MILO')
  elif kind=='lock-symlink':lock.unlink();lock.symlink_to(sentinel)
  elif kind=='cross-key':
   assert reserve(q,5,1)['ok'];other=next(f for f in q.glob('*.state') if f!=state)
   state.write_bytes(other.read_bytes())
  assert not reserve(q,7)['ok'],kind
  assert sentinel.read_bytes()==b'outside-unchanged'
 q=root/'public-directory';q.mkdir(mode=0o755);assert not reserve(q,7)['ok']
 target=root/'directory-target';target.mkdir(mode=0o700);q=root/'directory-link';q.symlink_to(target,target_is_directory=True)
 assert not reserve(q,7)['ok']
 # Exhaustion without billions of calls: independently encode a near-end valid record.
 q=root/'exhausted';assert reserve(q,1)['ok'];state=next(q.glob('*.state'))
 key=bytes(range(32));payload=b'DMRMI01\n'+struct.pack('>IQ',1,period-1)
 state.write_bytes(payload+hmac.digest(key,payload,'sha256'))
 before=state.read_bytes();assert not reserve(q,2)['ok'] and state.read_bytes()==before
 final=reserve(q,1);assert final['ok'] and final['offset']==period-1 and final['mi']==advance(1,period-1)
 assert not reserve(q,1)['ok']
 report=dict(passed=True,checked_utc=datetime.now(timezone.utc).isoformat(),architecture=platform.machine(),
  sequence_period_verified=period,small_jump_cross_checks=15,concurrent_process_reservations=24,concurrent_thread_reservations=24,
  process_restart_preserved_offset=True,independent_keys_preserved=True,invalid_capacities_rejected=True,
  initial_sync_crash_points=5,existing_sync_crash_points=5,post_rename_crash_checked=True,
  fsync_failure_cases=10,disk_full_and_random_failures_rejected=True,journal_tamper_cases=9,temp_collision_preserves_existing_file=True,
  directory_permission_and_symlink_rejected=True,finite_sequence_exhaustion_rejected=True,
  undefined_behavior_sanitizer=True,plaintext_keys_written=False,integrated_into_host=False,physical_power_loss_tested=False,radio_accessed=False,
  source_sha256={name:hashlib.sha256((P/name).read_bytes()).hexdigest() for name in ['native/rf-privacy/MiAllocator.cpp','native/rf-privacy/MiAllocator.hpp','scripts/test-fixtures/mi-allocator-cli.cpp','scripts/test-fixtures/mi-journal-faults.c']},
  scope='Real POSIX journal, flock, HMAC, file/directory fsync, atomic rename, fresh worker processes, simultaneous threads and injected syscall faults on isolated ARM64 Linux. No physical SD power-cut or Host integration assertion.')
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
