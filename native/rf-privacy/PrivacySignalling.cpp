// SPDX-License-Identifier: MIT
// Uses the separately supplied GPL Host codec. Protocol conventions cross-checked
// against ETSI TS 102 361-1 and pinned RadioFoundry MIT reference (see SIGNALLING.md).
#include "PrivacySignalling.hpp"
#include "DMRLC.h"
#include "DMRFullLC.h"
#include "DMRSlotType.h"
#include "DMRDefines.h"
#include "DMREMB.h"
#include "DMREmbeddedData.h"
#include "BPTC19696.h"
#include "Hamming.h"
#include "CRC.h"
#include "Sync.h"
namespace dmr::privacy {
namespace {
bool voiceLc(const LcBytes& lc) noexcept {
    const auto flco=lc[0]&0x3f;
    return (flco==0 || flco==3) && !(lc[0]&0x80) &&
        (lc[3] || lc[4] || lc[5]) && (lc[6] || lc[7] || lc[8]);
}
void dataBurst(Burst& data,std::uint8_t cc,std::uint8_t type) {
    CDMRSlotType slot;slot.setColorCode(cc);slot.setDataType(type);slot.getData(data.data());
    CSync::addDMRDataSync(data.data(),true);
}
std::uint32_t privacyField(std::uint8_t key) {
    const auto info=(unsigned(key)<<3)|5u;bool row[15]{};
    for(unsigned i=0;i<11;++i)row[i]=(info>>(10-i))&1;
    CHamming::encode15113_2(row);
    std::uint16_t code=0;unsigned parity=0;
    for(auto bit:row){code=(code<<1)|bit;parity^=bit;}
    code=(code<<1)|parity;std::uint32_t field=0;
    for(unsigned i=0;i<16;++i) {
        const auto bit=(code>>(15-i))&1u;
        field|=bit<<(31-((2*i*17)%32));field|=bit<<(31-(((2*i+1)*17)%32));
    }
    return field;
}
void putField(Burst& data,std::uint32_t field) noexcept {
    for(unsigned i=0;i<32;++i) {
        const unsigned n=116+i;const auto mask=std::uint8_t(0x80u>>(n%8));
        if(field&(1u<<(31-i)))data[n/8]|=mask;else data[n/8]&=std::uint8_t(~mask);
    }
}
}
bool privateLc(const LcBytes& input,LcBytes& output) noexcept {
    const auto work=input;output.fill(0);
    if(!voiceLc(work) || (work[2]&0x40))return false;
    output=work;output[1]=0x10;output[2]|=0x40;return true;
}
bool fullPrivateLc(const LcBytes& lc,std::uint8_t cc,bool terminator,Burst& output) noexcept {
    output.fill(0);
    if(cc>15 || !voiceLc(lc) || lc[1]!=0x10 || !(lc[2]&0x40))return false;
    try {
        Burst work{};CDMRLC link(lc.data());CDMRFullLC codec;
        const auto type=terminator?DT_TERMINATOR_WITH_LC:DT_VOICE_LC_HEADER;
        codec.encode(link,work.data(),type);dataBurst(work,cc,type);output=work;return true;
    }catch(...){output.fill(0);return false;}
}
bool privacyHeader(std::uint8_t keyId,std::uint32_t mi,std::uint32_t target,std::uint8_t cc,Burst& output) noexcept {
    output.fill(0);if(!mi || !target || target>0xffffff || cc>15)return false;
    try {
        std::uint8_t bytes[12]={0x25,0x10,keyId};
        for(unsigned n=0;n<4;++n)bytes[3+n]=mi>>(24-8*n);
        for(unsigned n=0;n<3;++n)bytes[7+n]=target>>(16-8*n);
        CCRC::addCCITT162(bytes,12);bytes[10]^=0x69;bytes[11]^=0x69;
        Burst work{};CBPTC19696 codec;codec.encode(bytes,work.data());
        dataBurst(work,cc,DT_VOICE_PI_HEADER);output=work;return true;
    }catch(...){output.fill(0);return false;}
}
bool voiceSignalling(const LcBytes& lc,std::uint8_t cc,std::uint8_t key,std::uint8_t index,const Burst& input,Burst& output) noexcept {
    auto work=input;output.fill(0);if(cc>15 || index>=6)return false;
    try {
        if(index==0)CSync::addDMRAudioSync(work.data(),true);
        else {
            unsigned char lcss=0;
            if(index<5){CDMRLC link(lc.data());CDMREmbeddedData embedded;embedded.setLC(link);lcss=embedded.getData(work.data(),index);}
            else putField(work,privacyField(key));
            CDMREMB emb;emb.setColorCode(cc);emb.setPI(false);emb.setLCSS(lcss);emb.getData(work.data());
        }
        output=work;return true;
    }catch(...){output.fill(0);return false;}
}
}
