#!/usr/bin/env python3
"""Check the real locked Host parser and RF ID policy offline; no modem/network."""
import argparse, hashlib, json, platform, subprocess, sys, tarfile, tempfile
from pathlib import Path
project=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(project/'dashboard'))
from dmr_dashboard.settings import validate,render
p=argparse.ArgumentParser();p.add_argument('--source-bundle',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
lock=json.loads((project/'upstream.lock.json').read_text());manifest=json.loads((args.source_bundle/'source-manifest.json').read_text())
archive=args.source_bundle/('host-'+lock['host']['commit']+'.tar.gz')
assert hashlib.sha256(archive.read_bytes()).hexdigest()==manifest['sha256'][archive.name]
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp)
 with tarfile.open(archive) as t:t.extractall(root,filter='data')
 source=next(path for path in root.iterdir() if path.is_dir())
 subprocess.run(['git','apply',str(project/'patches/host-dmr-only.patch')],cwd=source,check=True,capture_output=True,text=True)
 fixture={'callsign':'TEST1','dmr_id':1000001,'rf_whitelist_enabled':True,'rf_whitelist_ids':list(range(1000001,1000501))}
 (root/'enabled.ini').write_text(render(validate(fixture))['Host.ini'])
 (root/'disabled.ini').write_text(render(validate({**fixture,'rf_whitelist_enabled':False}))['Host.ini'])
 test=root/'policy.cpp';test.write_text(r'''
#include "Conf.h"
#include "DMRAccessControl.h"
#include <cassert>
#include <vector>
int main(int argc,char** argv) {
 assert(argc==3);
 CConf c(argv[1]);assert(c.read());auto ids=c.getDMRWhiteList();assert(ids.size()==500);
 assert(ids.front()==1000001 && ids.back()==1000500);assert(!c.getDMRSelfOnly());
 CDMRAccessControl::init({},ids,{},{},false,{},1000001);
 for(unsigned int id=1000001;id<=1000500;id++)assert(CDMRAccessControl::validateSrcId(id));
 assert(!CDMRAccessControl::validateSrcId(999999));assert(!CDMRAccessControl::validateSrcId(1000501));
 assert(CDMRAccessControl::validateTGId(1,true,91));assert(CDMRAccessControl::validateTGId(2,true,46001));
 CDMRAccessControl::init({},ids,{},{},false,{},1000999);
 assert(!CDMRAccessControl::validateSrcId(1000999)); // Own ID is not implicitly admitted with SelfOnly off
 CConf off(argv[2]);assert(off.read());assert(off.getDMRWhiteList().empty());
 CDMRAccessControl::init({},off.getDMRWhiteList(),{},{},false,{},1000001);
 assert(CDMRAccessControl::validateSrcId(1000501));
}
''')
 binary=root/'policy'
 subprocess.run(['g++','-std=c++17','-O2','-I'+str(source),str(test),str(source/'Conf.cpp'),str(source/'DMRAccessControl.cpp'),str(source/'Lights.cpp'),'-o',str(binary)],check=True)
 subprocess.run([str(binary),str(root/'enabled.ini'),str(root/'disabled.ini')],check=True)
 slot=(source/'DMRSlot.cpp').read_text();rf=slot.split('bool CDMRSlot::writeModem(',1)[1].split('void CDMRSlot::writeEndRF(',1)[0]
 net=slot.split('void CDMRSlot::writeNetwork(',1)[1].split('void CDMRSlot::setNetTalkerAlias(',1)[0]
 assert rf.count('CDMRAccessControl::validateSrcId(')==4
 assert 'CDMRAccessControl::validateSrcId(' not in net
 report={'passed':True,'architecture':platform.machine(),'host_commit':lock['host']['commit'],'allowed_ids_checked':500,'native_parser_kept_first_and_last_id':True,'native_policy_rejected_unlisted_ids':True,'native_policy_switch_off_restored_access':True,'native_self_only_disabled':True,'unlisted_station_own_id_rejected':True,'source_audit_rf_source_checks':4,'source_audit_network_path_has_no_source_whitelist_check':True,'radio_accessed':False,'scope':'Actual CConf/DMRAccessControl execution plus direction-boundary source audit; no physical RF or network forwarding test.'}
 args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
