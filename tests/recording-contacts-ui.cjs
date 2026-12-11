const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('dashboard/dmr_dashboard/static/recordings.js','utf8');
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.listeners={};this.textContent='';}
 append(...nodes){this.children.push(...nodes);}
 addEventListener(name,fn){this.listeners[name]=fn;}
 set innerHTML(_){throw new Error('Untrusted contact HTML must never be parsed');}
}
const ids={};const player=new Element('div');
ids['recording-audio']={pause(){},play(){return Promise.resolve();}};
ids['recording-playing']=new Element('p');
const document={documentElement:{lang:'zh-CN'},getElementById(id){return ids[id];},createElement(tag){return new Element(tag);},querySelector(){return player;}};
const code=source.slice(0,source.indexOf('async function refresh('))+'return {row,sourceLabel};})();';
const {row,sourceLabel}=vm.runInNewContext(code,{document,window:{DMRi18n:{t:x=>x}},URLSearchParams,Date});
const item={created:1700000000,slot:1,direction:'NET',source_id:1000001,target_id:9,private:false,audio_seconds:2.4,archive:'disabled',id:'0'.repeat(32),source_callsign:'TEST1',source_alias:'<img onerror=alert(1)>'};
const rendered=row(item),contact=rendered.children[2];
assert.equal(contact.children[0].textContent,'TEST1');
assert.equal(contact.children[1].textContent,'<img onerror=alert(1)>');
assert.equal(contact.children[2].textContent,'DMR ID 1000001');
rendered.children[6].children[0].listeners.click();
assert(ids['recording-playing'].textContent.includes('TEST1 (DMR ID 1000001)'));
assert(ids['recording-playing'].textContent.includes(item.source_alias));
const unknown={...item,source_callsign:'',source_alias:'',source_name:''};
assert.equal(row(unknown).children[2].children[0].textContent,'DMR ID 1000001');
assert.equal(sourceLabel(unknown),'DMR ID 1000001');
console.log('Contact text rendering, ID fallback and player label passed (simulated DOM, not browser visual acceptance).');
