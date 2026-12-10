// Test-only fixed MMDVM-Host signal encoders. No radio or network access.
#include "DMRFullLC.h"
#include "DMRLC.h"
#include "DMREMB.h"
#include "DMRSlotType.h"
#include "Sync.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <string>
void Log(unsigned int, const char*, ...) {}
int main(int argc,char**argv) {
    assert(argc==4);unsigned char burst[33]={};
    std::string kind=argv[1],value=argv[2];
    if(kind=="lc") {
        assert(value.size()==18);
        unsigned char bytes[9];
        for(unsigned i=0;i<9;++i)bytes[i]=std::stoul(value.substr(i*2,2),nullptr,16);
        unsigned type=std::stoul(argv[3]);
        CDMRLC lc(bytes);CDMRFullLC codec;codec.encode(lc,burst,type);
        CDMRSlotType slot;slot.setColorCode(1);slot.setDataType(type);slot.getData(burst);
        CSync::addDMRDataSync(burst,false);
    } else {
        assert(kind=="emb");unsigned code=std::stoul(value);
        CDMREMB emb;emb.setColorCode(code>>4);emb.setPI((code&8)!=0);
        emb.setLCSS((code>>1)&3);emb.getData(burst);
    }
    assert(std::fwrite(burst,1,33,stdout)==33);return 0;
}
