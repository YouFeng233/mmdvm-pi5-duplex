#!/usr/bin/env python3
"""Run application tests in a network-isolated ARM64 container and retain evidence."""
import argparse,hashlib,json,platform,sys,unittest
from datetime import datetime,timezone
from pathlib import Path
P=Path(__file__).resolve().parents[1];sys.path.insert(0,str(P/'dashboard'))
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
assert platform.machine()=='aarch64' and {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'}
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.unlink(missing_ok=True)
suite=unittest.defaultTestLoader.discover(str(P/'dashboard/tests'))
with a.output.with_suffix('.log').open('w') as log:result=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
if not result.wasSuccessful():raise SystemExit('Application tests failed; inspect '+str(a.output.with_suffix('.log')))
paths=[Path(__file__),*sorted((P/'dashboard/dmr_dashboard').glob('*.py')),*sorted((P/'dashboard/tests').glob('*.py'))]
paths.extend(P/'dashboard/dmr_dashboard/static'/name for name in ('settings.js','settings.html','settings.css','i18n.js','i18n-en.json'))
report=dict(passed=True,checked_utc=datetime.now(timezone.utc).isoformat(),architecture=platform.machine(),tests_run=result.testsRun,skipped=[dict(test=str(test),reason=reason) for test,reason in result.skipped],source_sha256={path.relative_to(P).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in paths},service_operations_simulated=True,physical_radio_accessed=False,real_power_cut_tested=False,scope='Full application tests, including private key transactions, fixed-file recovery, HTTP authentication/CSRF and redaction. System service actions use a controlled runner; not a live service or hardware acceptance.')
a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='source_sha256'}))
