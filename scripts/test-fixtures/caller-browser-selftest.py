"""Render synthetic API states in actual Chromium, in a disposable GUI VM only.
No backend, MQTT, RF, I2C or real BrandMeister connectivity assertion is made here.
"""
import copy,json,time
from pathlib import Path


def run(client,checks,details,screenshot,wait):
    assert Path('/etc/dmr-ui-selftest-image').is_file()
    assert Path('/etc/dmr-caller-browser-selftest-image').is_file()
    assert not Path('/etc/dmr-ui-overlay.json').exists(), 'Requires unchanged release application'
    states=json.loads(Path('/usr/local/lib/dmr-caller-browser-states.json').read_text())
    active=states['both-active'];history=states['both-last']['history']
    assert active['slots']['1']['callsign']=='TEST1' and active['slots']['2']['callsign']=='TEST2'
    active['slots']['2']['source']='network'
    active['history']=copy.deepcopy(history)
    active['history'][0]['source']='network';active['history'][1]['source']='rf'
    active['networks']={'Synthetic UI fixture':{'state':'connected','reason':'','received':0}}
    ev=client.evaluate
    def install(state):
        ev('window.__callerFixture='+json.dumps(state)+';window.__callerOriginalFetch=window.fetch;window.fetch=async function(input,init){const u=new URL(typeof input==="string"?input:input.url,location.href);if(u.origin===location.origin&&u.pathname==="/api/state"){const data=structuredClone(window.__callerFixture);data.now=Date.now()/1000;return new Response(JSON.stringify(data),{headers:{"Content-Type":"application/json"}})}return window.__callerOriginalFetch(input,init)};true')
        wait(lambda:ev('document.querySelector("#slot1 .callsign").textContent==="TEST1" && document.querySelector("#slot2 .callsign").textContent==="TEST2"'),30)
    def restore():
        ev('if(window.__callerOriginalFetch){window.fetch=window.__callerOriginalFetch;delete window.__callerOriginalFetch;delete window.__callerFixture}true')
    def navigate(path):
        client.call('Page.navigate',{'url':'http://127.0.0.1:8080'+path})
        wait(lambda:ev('location.href==='+json.dumps('http://127.0.0.1:8080'+path)+' && document.readyState==="complete" && document.documentElement.dataset.dmrReady==="1"'),60)
        install(active)
    def record(name,expression):
        value=ev(expression);checks['caller_browser_'+name]=bool(value)
        assert value,name
    try:
        install(active)
        record('both_slots_active','[1,2].every(n=>document.querySelector("#slot"+n).classList.contains("active"))')
        record('ids_names_targets_sources','document.querySelector("#slot1 .dmr-id").textContent==="DMR ID 1000001" && document.querySelector("#slot1 .identity strong").textContent==="Example One" && document.querySelector("#slot1 .target").textContent==="TG 91" && document.querySelector("#slot1 .source").textContent==="Local RF" && document.querySelector("#slot2 .target").textContent==="TG 46001" && document.querySelector("#slot2 .source").textContent==="Network NET"')
        wait(lambda:ev('[...document.querySelectorAll(".identity .country-flag")].length===2 && [...document.querySelectorAll(".identity .country-flag")].every(i=>i.complete&&i.naturalWidth>0)'),30)
        record('actual_flag_images_loaded','document.querySelector("#slot1 .country-flag").getAttribute("src")==="/flags/au.svg" && document.querySelector("#slot2 .country-flag").getAttribute("src")==="/flags/cn.svg"')
        record('stable_grey_cards','[1,2].every(n=>getComputedStyle(document.querySelector("#slot"+n)).backgroundColor==="rgb(148, 148, 148)")')
        record('small_rf_green_and_network_red','getComputedStyle(document.querySelector("#slot1 .state")).backgroundColor==="rgb(40, 123, 37)" && getComputedStyle(document.querySelector("#slot2 .state")).backgroundColor==="rgb(209, 17, 65)" && getComputedStyle(document.querySelector("#slot2 .duration")).backgroundColor==="rgb(209, 17, 65)"')
        record('no_animated_cards','[...document.querySelectorAll(".slot,.slot *")].every(e=>getComputedStyle(e).animationName==="none" && getComputedStyle(e).transitionDuration==="0s")')
        record('screen_no_page_overflow','innerWidth===800 && innerHeight===480 && document.documentElement.scrollWidth<=800 && document.documentElement.scrollHeight<=480')
        screenshot(client,'active-caller-screen-en')
        ev('document.querySelector("[data-filter=rf]").click();true')
        record('rf_history_filter','document.querySelectorAll("#history tr").length===1 && document.querySelector("#history tr").children[5].textContent==="RF"')
        ev('document.querySelector("[data-filter=network]").click();true')
        record('network_history_filter','document.querySelectorAll("#history tr").length===1 && document.querySelector("#history tr").children[5].textContent==="NET"')
        ev('document.querySelector("[data-filter=all]").click();true')
        record('all_history_filter','document.querySelectorAll("#history tr").length===2')
        ev('window.__callerFixture.slots["1"].status="end";true')
        wait(lambda:ev('!document.querySelector("#slot1").classList.contains("active") && document.querySelector("#slot2").classList.contains("active")'),30)
        record('one_slot_ends_independently','document.querySelector("#slot1 .state").textContent==="Last call" && document.querySelector("#slot2 .state").textContent==="Network downlink"')
        restore();navigate('/screen?lang=zh-CN')
        record('chinese_active_labels','document.documentElement.lang==="zh-CN" && document.querySelector("#slot1 .state").textContent==="本地接收" && document.querySelector("#slot2 .state").textContent==="网络下行"')
        screenshot(client,'active-caller-screen-zh')
        restore();client.call('Emulation.setDeviceMetricsOverride',{'width':1280,'height':900,'deviceScaleFactor':1,'mobile':False});navigate('/dashboard?lang=zh-CN')
        record('desktop_full_ids_and_flags','!document.body.classList.contains("screen") && document.querySelector("#history tr").children[1].textContent.includes("100000") && document.querySelectorAll("#history .country-flag").length===2')
        record('desktop_readable_weight_and_no_overflow','parseFloat(getComputedStyle(document.querySelector("#history td")).fontWeight)>=600 && document.documentElement.scrollWidth<=innerWidth')
        screenshot(client,'active-caller-desktop-zh')
        unknown=next(x for x in states['network-last-slot2']['history'] if x['dmr_id']==1000999)
        unknown=copy.deepcopy(unknown);unknown['status']='active'
        ev('window.__callerFixture.slots["2"]='+json.dumps(unknown)+';true')
        wait(lambda:ev('document.querySelector("#slot2 .callsign").textContent==="1000999"'),30)
        record('unknown_id_text_without_false_flag','document.querySelector("#slot2 .dmr-id").textContent==="DMR ID 1000999" && !document.querySelector("#slot2 .country-flag") && document.querySelector("#slot2 .identity span").textContent.includes("未收录")')
        ev('window.__callerFixture.modem={open:null,problem:"connection_evidence_unavailable"};true')
        wait(lambda:ev('document.querySelector("#modem").textContent.includes("通信状态未知")'),30)
        record('unknown_diagnostics_label_not_failure','!document.querySelector("#modem").textContent.includes("初始化失败")')
        record('unknown_diagnostics_keep_caller_cards','[1,2].every(n=>document.querySelector("#slot"+n).classList.contains("active"))')
        details['caller_browser_scope']={'synthetic_api_responses_in_browser':True,'backend_modified':False,'application_source_overlaid':False,'actual_chromium_dom_and_css':True,'flags_loaded_from_production_static_resources':True,'real_rf_or_mqtt_assertion':False,'fixture_origin':'Synthetic snapshots captured from the separately verified Preview13 ARM64 caller pipeline; slot2 source changed to network to exercise both activity colours.'}
    finally:
        restore();client.call('Emulation.clearDeviceMetricsOverride');client.call('Page.navigate',{'url':'http://127.0.0.1:8080/screen?lang=en'})
        wait(lambda:ev('location.pathname==="/screen" && document.documentElement.dataset.dmrReady==="1"'),60)
