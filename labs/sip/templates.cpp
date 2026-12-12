// SPDX-License-Identifier: GPL-2.0-or-later
// Generate clear test link control and EMB templates with the pinned Host.
#include "DMRDefines.h"
#include "DMRFullLC.h"
#include "DMRLC.h"
#include "DMREMB.h"
#include "DMREmbeddedData.h"
#include "DMRSlotType.h"
#include "Sync.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
void Log(unsigned int, const char*, ...) {}
int main(int argc,char **argv) {
    if(argc!=4) return 1;
    unsigned src=std::stoul(argv[1]),dst=std::stoul(argv[2]);
    if(!src||!dst||src>0xffffff||dst>0xffffff) return 1;
    CDMRLC lc(std::strcmp(argv[3],"pc")==0 ? FLCO::USER_USER : FLCO::GROUP,src,dst);
    CDMREmbeddedData embedded;
    embedded.setLC(lc);
    for(int i=-1;i<=6;++i) {
        unsigned char burst[33]={};
        if(i<0||i==6) {
            unsigned char type=i<0 ? DT_VOICE_LC_HEADER : DT_TERMINATOR_WITH_LC;
            CDMRFullLC full;
            full.encode(lc,burst,type);
            CDMRSlotType slot;
            slot.setColorCode(1);
            slot.setDataType(type);
            slot.getData(burst);
            CSync::addDMRDataSync(burst,false);
        } else if(i==0) {
            CSync::addDMRAudioSync(burst,false);
        } else {
            CDMREMB emb;
            emb.setColorCode(1);
            emb.setPI(false);
            emb.setLCSS(embedded.getData(burst,i));
            emb.getData(burst);
        }
        if(std::fwrite(burst,1,33,stdout)!=33) return 2;
    }
    return 0;
}
