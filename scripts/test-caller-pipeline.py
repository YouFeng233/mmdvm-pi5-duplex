#!/usr/bin/env python3
"""Real ARM64 core MQTT -> identity SQLite -> public HTTP state -> OLED rendering.
Reuses the isolated duplex forwarding test and all of its provenance checks.
Only synthetic identities and system display fields are used; no physical I2C.
"""
import copy, importlib.util, json, signal, sqlite3, sys, threading, time
from http.server import ThreadingHTTPServer
from PIL import Image  # Fail before core setup if the rendering dependency is missing.
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT/'dashboard'))
from dmr_dashboard.state import State
from dmr_dashboard.identities import IdentityLookup
from dmr_dashboard.mqtt import start
from dmr_dashboard.server import handler
from dmr_dashboard.oled import frame
from dmr_dashboard.settings import validate, oled_config

spec=importlib.util.spec_from_file_location('rf_forwarding',PROJECT/'scripts/test-rf-forwarding.py')
rf=importlib.util.module_from_spec(spec);spec.loader.exec_module(rf)

class RecordedState(State):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.events=[]
    def ingest(self,topic,payload):
        with self.lock:
            accepted=super().ingest(topic,payload)
            if topic=='dmr-host/json':
                data=json.loads(payload).get('DMR')
                if isinstance(data,dict):
                    self.events.append(dict(payload=data,accepted=accepted))
            return accepted

class PipelineScenario(rf.Scenario):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        identities=self.root/'identities.sqlite'
        with sqlite3.connect(identities) as db:
            db.execute('CREATE TABLE identities (id INTEGER PRIMARY KEY,callsign TEXT,name TEXT,city TEXT,state TEXT,country TEXT)')
            db.executemany('INSERT INTO identities VALUES (?,?,?,?,?,?)',[
                (rf.ALLOWED,'TEST1','Example One','Perth','','Australia'),
                (rf.BLOCKED,'TEST2','Example Two','Shanghai','','China')])
        self.state=RecordedState(self.root/'calls.sqlite',identities=IdentityLookup(identities))
        self.state.system={'temperature':46,'ip_addresses':['192.0.2.1'],'timezone':'UTC'}
        self.state.services={'host':'active','gateway':'active'}
        self.client=start(self.state)
        self.http=ThreadingHTTPServer(('127.0.0.1',0),handler(self.state))
        self.http_thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.http_thread.start()
        self.base='http://127.0.0.1:'+str(self.http.server_address[1])
        self.opener=build_opener(ProxyHandler({}))
        self.dual_done=False;self.telemetry={}
        self.captures=rf.DIAGNOSTICS/('caller-'+str(self.enabled).lower())
        self.captures.mkdir(exist_ok=True)
        self.oled=oled_config(validate(dict(callsign='TEST1',dmr_id=rf.STATION,oled_model='sh1106_128x64')))

    def snapshot(self):
        with self.opener.open(self.base+'/api/state',timeout=3) as response:
            assert response.status==200
            return json.load(response)

    def wait_state(self,predicate):
        until=time.monotonic()+3
        while True:
            snap=self.snapshot()
            if predicate(snap):return snap
            assert time.monotonic()<until,'Actual MQTT/HTTP state did not reach expected state'
            self.pump(.05)

    def capture(self,name,snap):
        frame(snap,self.oled,(128,64)).save(self.captures/(name+'.png'))
        (self.captures/(name+'.json')).write_text(json.dumps(snap,indent=2)+'\n')

    def dual_calls(self):
        # Both are admitted only in the whitelist-off scenario. Keep each slot
        # active while ending the other, using real core RF events throughout.
        self.wait_state(lambda s:s['broker'] and s['modem'].get('open'))
        for slot,src,dst in ((1,rf.ALLOWED,91),(2,rf.BLOCKED,46001)):
            cmd=0x18 if slot==1 else 0x1a
            self.packet(cmd,b'\x41'+self.frame('lc',src,dst));self.pump(.15)
            self.packet(cmd,b'\x20'+self.frame('voice',src,dst));self.pump(.1)
        snap=self.wait_state(lambda s:all(s['slots'][str(n)] and s['slots'][str(n)]['status']=='active' for n in (1,2)))
        for slot,src,call,dst,country in ((1,rf.ALLOWED,'TEST1',91,'Australia'),(2,rf.BLOCKED,'TEST2',46001,'China')):
            entry=snap['slots'][str(slot)]
            assert (entry['dmr_id'],entry['callsign'],entry['target'],entry['country'],entry['source'])==(src,call,dst,country,'rf')
        self.capture('both-active',snap)
        self.packet(0x18,b'\x42'+self.frame('lc',rf.ALLOWED,91,2));self.packet(0x19)
        snap=self.wait_state(lambda s:s['slots']['1']['status']=='end' and s['slots']['2']['status']=='active')
        self.capture('slot2-still-active',snap)
        self.packet(0x1a,b'\x42'+self.frame('lc',rf.BLOCKED,46001,2));self.packet(0x1b)
        snap=self.wait_state(lambda s:all(s['slots'][str(n)]['status']=='end' for n in (1,2)))
        self.capture('both-last',snap)
        self.telemetry['independent_simultaneous_slots']=True

    def call(self,src,slot):
        if not self.enabled and not self.dual_done:
            self.dual_done=True;self.dual_calls()
        before=len(self.state.events)
        super().call(src,slot)
        expected=not self.enabled or src==rf.ALLOWED
        events=self.state.events[before:]
        starts=[e for e in events if e['payload'].get('action') in ('start','late_entry') and e['accepted']]
        if expected:
            assert any(e['payload'].get('src_id')==src and e['payload'].get('slot')==slot for e in starts)
            snap=self.wait_state(lambda s:s['slots'][str(slot)] and s['slots'][str(slot)]['status']=='end')
            entry=snap['slots'][str(slot)]
            assert entry['dmr_id']==src and entry['source']=='rf'
            assert entry['callsign']==({rf.ALLOWED:'TEST1',rf.BLOCKED:'TEST2'}.get(src,str(src)))
            if src==rf.STATION: assert entry['country']=='' and entry['name']==''
        else:
            assert not starts,'Rejected RF caller appeared active in public state'

    def network_call(self,slot):
        before=len(self.state.events)
        super().network_call(slot)
        events=self.state.events[before:]
        assert any(e['accepted'] and e['payload'].get('action')=='start' and e['payload'].get('source')=='network' and e['payload'].get('slot')==slot for e in events)
        snap=self.wait_state(lambda s:s['slots'][str(slot)] and s['slots'][str(slot)]['status']=='end')
        entry=snap['slots'][str(slot)]
        assert (entry['dmr_id'],entry['callsign'],entry['country'],entry['source'])==(rf.BLOCKED,'TEST2','China','network')
        self.capture('network-last-slot'+str(slot),snap)

    def close(self):
        try:
            if sys.exc_info()[0] is None:
                snap=self.snapshot()
                assert snap['broker'] and all(snap['slots'][str(n)]['status']!='active' for n in (1,2))
                assert all(p.poll() is None for p in self.processes)
                assert any(n['state']=='connected' for n in snap['networks'].values())
                with self.opener.open(self.base+'/country-codes.json',timeout=3) as response: countries=json.load(response)
                for country,code in (('australia','au'),('china','cn')):
                    assert countries[country]==code
                    with self.opener.open(self.base+'/flags/'+code+'.svg',timeout=3) as response: assert b'<svg' in response.read()
                events=copy.deepcopy(self.state.events)
                (self.captures/'core-events.json').write_text(json.dumps(events,indent=2)+'\n')
                self.telemetry.update(actual_mqtt_to_http_state=True,sqlite_identity_lookup=True,
                    unknown_identity_keeps_numeric_id=True if not self.enabled else None,rf_rejections_not_shown_active=True if self.enabled else None,
                    both_network_slots_finished=True,country_mapping_and_svg_resources=True,
                    oled_rendered_from_http_state=True,event_count=len(events),history_count=len(snap['history']),
                    scope='Real core MQTT, real identity lookup, public HTTP state and OLED software rendering. Synthetic identity/system fields; no browser DOM or physical I2C assertion.')
        finally:
            super().close()
            self.client.disconnect();self.client.loop_stop()
            self.http.shutdown();self.http.server_close();self.http_thread.join(timeout=3)
            self.state.close()

    def run(self):
        result=super().run()
        return {**result,'caller_pipeline':self.telemetry}

if __name__=='__main__': rf.main(scenario_factory=PipelineScenario)
