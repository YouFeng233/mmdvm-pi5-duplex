// Test-only generator. Uses the pinned upstream DMR encoders; no radio device access.
#include "DMRFullLC.h"
#include "DMRCSBK.h"
#include "DMRSlotType.h"
#include "DMRDefines.h"
#include "BPTC19696.h"
#include "CRC.h"
#include "Sync.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
void Log(unsigned int, const char*, ...) {}
int main(int argc,char** argv) {
 assert(argc==5);std::string kind=argv[1];unsigned src=std::stoul(argv[2]),dst=std::stoul(argv[3]);unsigned char type=std::stoul(argv[4]);unsigned char frame[33]={};
 if(kind=="decode") {
  assert(std::fread(frame,1,33,stdin)==33);CDMRSlotType slot;slot.putData(frame);if(slot.getDataType()!=type)return 0;CDMRFullLC codec;CDMRLC* lc=codec.decode(frame,type);assert(lc);
  std::printf("%u %u\n",lc->getSrcId(),lc->getDstId());delete lc;return 0;
 }
 if(kind=="wake") {
  unsigned char data[12]={};data[0]=0xB8;data[4]=dst>>16;data[5]=dst>>8;data[6]=dst;data[7]=src>>16;data[8]=src>>8;data[9]=src;
  CCRC::addCCITT162(data,12);data[10]^=CSBK_CRC_MASK[0];data[11]^=CSBK_CRC_MASK[1];CBPTC19696 b;b.encode(data,frame);
  CDMRCSBK check;assert(check.put(frame));assert(check.getSrcId()==src && check.getCSBKO()==CSBKO::BSDWNACT);
 } else if(kind=="lc" || kind=="private-lc") {
  CDMRLC lc(FLCO::GROUP,src,dst);unsigned char raw[9];lc.getData(raw);if(kind=="private-lc"){raw[1]=0x10;raw[2]|=0x40;}CDMRLC prepared(raw);CDMRFullLC codec;codec.encode(prepared,frame,type);CDMRLC* check=codec.decode(frame,type);assert(check && check->getSrcId()==src && check->getDstId()==dst);delete check;
 } else {
  assert(kind=="voice");std::memcpy(frame,DMR_SILENCE_DATA+2,33);CSync::addDMRAudioSync(frame,false);
 }
 if(kind!="voice") {CDMRSlotType slot;slot.setColorCode(1);slot.setDataType(type);slot.getData(frame);CSync::addDMRDataSync(frame,false);}
 assert(std::fwrite(frame,1,33,stdout)==33);return 0;
}
