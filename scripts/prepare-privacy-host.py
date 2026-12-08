#!/usr/bin/env python3
"""Generate the reviewable experiment patch against the already DMR-only Host."""
import argparse,difflib
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--patch-output',type=Path,required=True);a=p.parse_args()
files=['Conf.h','Conf.cpp','DMRSlot.h','DMRSlot.cpp','DMRControl.h','DMRControl.cpp','MMDVM-Host.cpp']
old={name:(a.source/name).read_text() for name in files};new=dict(old)
def replace(file,before,after,count=1):
 assert new[file].count(before)==count,(file,before,new[file].count(before))
 new[file]=new[file].replace(before,after)
replace('Conf.h','\tbool         getDMREnabled() const;','\tbool         getDMRPrivacyEnabled() const;\n\tstd::string  getDMRPrivacyKeyFile() const;\n\tstd::string  getDMRPrivacyStateDirectory() const;\n\tbool         getDMREnabled() const;')
replace('Conf.h','\tbool         m_dmrEnabled;','\tbool         m_dmrPrivacyEnabled;\n\tstd::string  m_dmrPrivacyKeyFile;\n\tstd::string  m_dmrPrivacyStateDirectory;\n\tbool         m_dmrEnabled;')
replace('Conf.cpp','m_dmrEnabled(false),','m_dmrPrivacyEnabled(false),\nm_dmrPrivacyKeyFile("/etc/mmdvm-dmr/RFPrivacy.key"),\nm_dmrPrivacyStateDirectory("/var/lib/mmdvm-dmr/privacy"),\nm_dmrEnabled(false),')
replace('Conf.cpp','bool CConf::getDMREnabled() const','bool CConf::getDMRPrivacyEnabled() const { return m_dmrPrivacyEnabled; }\nstd::string CConf::getDMRPrivacyKeyFile() const { return m_dmrPrivacyKeyFile; }\nstd::string CConf::getDMRPrivacyStateDirectory() const { return m_dmrPrivacyStateDirectory; }\n\nbool CConf::getDMREnabled() const')
replace('Conf.cpp','''\t\t\telse if (::strcmp(key, "Beacons") == 0)''','''\t\t\telse if (::strcmp(key, "PrivacyEnable") == 0) {
                if (::strcmp(value,"0") && ::strcmp(value,"1")) { ::fclose(fp); return false; }
                m_dmrPrivacyEnabled = ::strcmp(value,"1") == 0;
            } else if (::strcmp(key,"PrivacyKeyFile") == 0)
                m_dmrPrivacyKeyFile = value;
            else if (::strcmp(key,"PrivacyStateDirectory") == 0)
                m_dmrPrivacyStateDirectory = value;
            else if (::strcmp(key, "Beacons") == 0)''')
replace('DMRSlot.h','#include "DMRLC.h"','#include "DMRLC.h"\n#include "QueueCipher.hpp"')
replace('DMRSlot.h','\tvoid enable(bool enabled);','\tvoid configurePrivacy(bool enabled,const std::string& keyFile,const std::string& directory);\n\tvoid enable(bool enabled);')
replace('DMRSlot.h','\tunsigned int               m_rcCommand;','\tunsigned int               m_rcCommand;\n\tunsigned int               m_privacyTimeout;\n\tdmr::privacy::QueueCipher  m_rfPrivacy;\n\tdmr::privacy::QueueCipher  m_netPrivacy;\n\tbool                       m_rfInputPrivate;\n\tvoid writePrivacyQueue(const unsigned char* data,bool network);')
replace('DMRSlot.cpp','m_rcCommand(0U)','m_rcCommand(0U),\nm_privacyTimeout(timeout),\nm_rfPrivacy(),\nm_netPrivacy(),\nm_rfInputPrivate(false)')
replace('DMRSlot.cpp','m_netLC = lc;','m_netLC = lc;\n            m_netPrivacy.reset();',3)
replace('DMRSlot.cpp','m_rfLC = lc;','m_rfLC = lc;\n                m_rfPrivacy.reset();\n                m_rfInputPrivate = false;',2)
# Upstream sends synthetic network late-entry headers through writeQueueRF.
# Keep that legacy path when disabled, but select network state when required.
start=new['DMRSlot.cpp'].index('void CDMRSlot::writeNetwork(const CDMRData&')
end=new['DMRSlot.cpp'].index('void CDMRSlot::setNetTalkerAlias(',start)
part=new['DMRSlot.cpp'][start:end]
assert part.count('writeQueueRF(start);')==4
part=part.replace('writeQueueRF(start);','if(m_netPrivacy.enabled())writeQueueNet(start);else writeQueueRF(start);')
new['DMRSlot.cpp']=new['DMRSlot.cpp'][:start]+part+new['DMRSlot.cpp'][end:]

start=new['DMRSlot.cpp'].index('void CDMRSlot::writeQueueRF(');end=new['DMRSlot.cpp'].index('void CDMRSlot::writeNetworkRF(',start)
part=new['DMRSlot.cpp'][start:end];needle='\tunsigned char len = DMR_FRAME_LENGTH_BYTES + 2U;';assert part.count(needle)==1
part=part.replace(needle,'\tif (m_rfPrivacy.enabled()) { writePrivacyQueue(data,false); return; }\n\n'+needle)
new['DMRSlot.cpp']=new['DMRSlot.cpp'][:start]+part+new['DMRSlot.cpp'][end:]
start=new['DMRSlot.cpp'].index('void CDMRSlot::writeQueueNet(');end=new['DMRSlot.cpp'].index('void CDMRSlot::init(',start)
part=new['DMRSlot.cpp'][start:end];assert part.count(needle)==1
part=part.replace(needle,'\tif (m_netPrivacy.enabled()) { writePrivacyQueue(data,true); return; }\n\n'+needle)
new['DMRSlot.cpp']=new['DMRSlot.cpp'][:start]+part+new['DMRSlot.cpp'][end:]
replace('DMRSlot.cpp','''void CDMRSlot::init(''','''void CDMRSlot::configurePrivacy(bool enabled,const std::string& file,const std::string& directory)
{
    m_rfPrivacy.configure(enabled,file,directory,m_colorCode,m_privacyTimeout);
    m_netPrivacy.configure(enabled,file,directory,m_colorCode,m_privacyTimeout);
    if(enabled && (!m_rfPrivacy.available() || !m_netPrivacy.available()))
        LogWarning("DMR Slot %u RF privacy required but key/config unavailable",m_slotNo);
}
void CDMRSlot::writePrivacyQueue(const unsigned char* data,bool network)
{
    auto& cipher=network?m_netPrivacy:m_rfPrivacy;
    dmr::privacy::LcBytes call{},auxiliary{};
    auto* lc=network?m_netLC:m_rfLC;
    if(lc)lc->getData(call.data());
    const CDMREmbeddedData* selected=nullptr;
    if(network) {
        if(m_netAliasNow)selected=m_netAliasNow;
        else if(!m_embeddedLCOnly && m_netEmbeddedData[m_netEmbeddedReadN].isValid())selected=&m_netEmbeddedData[m_netEmbeddedReadN];
        else selected=&m_netEmbeddedLC;
    } else {
        if(!m_embeddedLCOnly && m_rfEmbeddedData[m_rfEmbeddedReadN].isValid())selected=&m_rfEmbeddedData[m_rfEmbeddedReadN];
        else selected=&m_rfEmbeddedLC;
    }
    const auto* aux=(selected && selected->getRawData(auxiliary.data()))?&auxiliary:nullptr;
    dmr::privacy::HostFrame input{};::memcpy(input.data(),data,input.size());
    const auto converted=cipher.filter(input,call,aux);
    const unsigned char len=DMR_FRAME_LENGTH_BYTES+2U;
    if(converted.error || m_queue.freeSpace()<converted.count*(len+1U)) {
        cipher.abort();m_queue.clear();
        // Also discard frames already passed to CModem and ask hardware to abort.
        const bool stopped=m_modem->writeDMRAbort(m_slotNo);
        if(converted.error)LogWarning("DMR Slot %u RF privacy call rejected: %s",m_slotNo,converted.error);
        else LogWarning("DMR Slot %u RF privacy queue overflow; call suppressed",m_slotNo);
        if(!stopped)LogWarning("DMR Slot %u RF privacy modem abort failed; call remains suppressed",m_slotNo);
        return;
    }
    for(unsigned i=0;i<converted.count;++i) {
        m_queue.addData(&len,1U);m_queue.addData(converted.frames[i].data(),len);
    }
}

void CDMRSlot::init(''')
start=new['DMRSlot.cpp'].index('void CDMRSlot::writeNetworkRF(const unsigned char* data, unsigned char dataType, FLCO')
pos=new['DMRSlot.cpp'].index('\tCDMRData dmrData;',start)
guard='''    if(m_rfPrivacy.enabled()) {
        if(dataType==DT_VOICE_LC_HEADER && m_rfLC) {
            unsigned char lc[9U];m_rfLC->getData(lc);m_rfInputPrivate=(lc[2]&0x40U)!=0;
        }
        if(dataType==DT_VOICE_PI_HEADER)m_rfInputPrivate=true;
        if(m_rfInputPrivate)return; // Reverse decrypt is not implemented.
        if(dataType!=DT_VOICE_LC_HEADER && dataType!=DT_TERMINATOR_WITH_LC && dataType!=DT_VOICE && dataType!=DT_VOICE_SYNC)return;
    }

'''
new['DMRSlot.cpp']=new['DMRSlot.cpp'][:pos]+guard+new['DMRSlot.cpp'][pos:]
replace('DMRControl.h','\tvoid enable(bool enabled);','\tvoid configurePrivacy(bool enabled,const std::string& file,const std::string& directory);\n\tvoid enable(bool enabled);')
replace('DMRControl.cpp','void CDMRControl::enable(bool enabled)','void CDMRControl::configurePrivacy(bool enabled,const std::string& file,const std::string& directory)\n{\n    m_slot1.configurePrivacy(enabled,file,directory);m_slot2.configurePrivacy(enabled,file,directory);\n}\n\nvoid CDMRControl::enable(bool enabled)')
needle='\t\tm_dmr = new CDMRControl(id, colorCode, callHang, selfOnly, embeddedLCOnly, dumpTAData, talkerAlias, prefixes, blackList, whiteList, slot1TGWhiteList, slot2TGWhiteList, m_timeout, m_modem, m_dmrNetwork, m_duplex, m_dmrLookup, rssi, jitter, ovcm, protect);'
replace('MMDVM-Host.cpp',needle,needle+'\n        m_dmr->configurePrivacy(m_conf.getDMRPrivacyEnabled(),m_conf.getDMRPrivacyKeyFile(),m_conf.getDMRPrivacyStateDirectory());')
replace('MMDVM-Host.cpp','\t\t\t} else if (arg.substr(0,1) == "-") {','\t\t\t} else if (arg == "--capabilities") {\n                ::puts("{\\"schema\\":1,\\"rf_privacy_downlink\\":true,\\"experimental\\":true,\\"algorithm\\":\\"dmra-aes256\\",\\"reverse_decryption\\":false,\\"privacy_transaction_guard\\":true}");\n                return 0;\n\t\t\t} else if (arg.substr(0,1) == "-") {')
replace('MMDVM-Host.cpp','#include <cstdio>','#include <cstdio>\n#include <cerrno>\n#include <sys/stat.h>')
replace('MMDVM-Host.cpp','\t\thost = new CMMDVMHost(std::string(iniFile));','''        struct stat transaction{};
        if(::lstat("/etc/mmdvm-dmr/.RFPrivacy.pending",&transaction)==0 || errno!=ENOENT) {
            ::fprintf(stderr,"RF privacy configuration transaction pending; Host startup blocked\\n");
            return 1;
        }
\t\thost = new CMMDVMHost(std::string(iniFile));''')
patch=''.join(''.join(difflib.unified_diff(old[name].splitlines(True),new[name].splitlines(True),fromfile='a/'+name,tofile='b/'+name)) for name in files)
a.patch_output.write_text(patch)
for name in files:(a.source/name).write_text(new[name])
print('Generated experiment patch:',len(files),'Host files')
