// Isolated test inspector. The key is the public test vector 00..1f, never production.
#include "BurstCipher.hpp"
#include "DMRFullLC.h"
#include "DMRSlotType.h"
#include "DMREMB.h"
#include "DMREmbeddedData.h"
#include "BPTC19696.h"
#include "CRC.h"
extern "C" {
#include "ambeFec.h"
}
#include <cassert>
#include <cstdio>
#include <iostream>
#include <sstream>
#include <string>
using namespace dmr::privacy;
void Log(unsigned int,const char*,...) {}
static Burst parse(const std::string& text){assert(text.size()==66);Burst b{};for(unsigned i=0;i<33;++i){unsigned n;assert(std::sscanf(text.c_str()+2*i,"%2x",&n)==1);b[i]=n;}return b;}
static void hex(const unsigned char* data,unsigned n){for(unsigned i=0;i<n;++i)std::printf("%02x",data[i]);}
static bool sync(const Burst& b,bool voice){const unsigned char a[6]={0x75,0x5f,0xd7,0xdf,0x75,0xf7},d[6]={0xdf,0xf5,0x7d,0x75,0xdf,0x5d};const auto* p=voice?a:d;for(unsigned i=0;i<48;++i)if(((b[(108+i)/8]>>(7-(108+i)%8))&1)!=((p[i/8]>>(7-i%8))&1))return false;return true;}
int main(int argc,char** argv){
 assert(argc==1 || (argc==2 && std::string(argv[1])=="--alternate-test-key"));
 std::string line;CDMREmbeddedData collector;Key key{};for(unsigned i=0;i<32;++i)key[i]=i;if(argc==2)key.fill(0xff);
 while(std::getline(std::cin,line)){
  std::istringstream fields(line);char mode;fields>>mode;Position position{};unsigned index=0;std::string raw;
  if(mode=='D'){fields>>position.mi>>position.superframe>>index;position.burst=index;}fields>>raw;auto b=parse(raw);
  if(mode=='D'||mode=='P'){
   if(mode=='D'){Burst output{};assert(transformBurst(key,position,b,output));b=output;}
   unsigned char frames[3][9]{};ambeFullBurstSplit(b.data(),frames);
   for(auto& f:frames){f[7]&=0xee;f[8]&=0xee;}
   std::printf("{\"parameters\":\"");hex(&frames[0][0],27);std::puts("\"}");continue;
  }
  assert(mode=='I');
  if(sync(b,false)){
   CDMRSlotType slot;slot.putData(b.data());const auto type=slot.getDataType();
   if(type==1 || type==2){CDMRFullLC lc;auto* parsed=lc.decode(b.data(),type);assert(parsed);unsigned char data[9]{};parsed->getData(data);delete parsed;std::printf("{\"kind\":\"lc\",\"type\":%u,\"cc\":%u,\"lc\":\"",type,slot.getColorCode());hex(data,9);std::puts("\"}");}
   else if(type==0){unsigned char data[12]{};CBPTC19696 codec;codec.decode(b.data(),data);data[10]^=0x69;data[11]^=0x69;assert(CCRC::checkCCITT162(data,12));const auto mi=(std::uint32_t(data[3])<<24)|(std::uint32_t(data[4])<<16)|(std::uint32_t(data[5])<<8)|data[6];const auto target=(unsigned(data[7])<<16)|(unsigned(data[8])<<8)|data[9];std::printf("{\"kind\":\"pi\",\"algorithm\":%u,\"fid\":%u,\"key_id\":%u,\"mi\":%u,\"target\":%u,\"cc\":%u}\n",data[0],data[1],data[2],mi,target,slot.getColorCode());}
   else std::printf("{\"kind\":\"data\",\"type\":%u}\n",type);
  }else{
   const bool a=sync(b,true);CDMREMB emb;emb.putData(b.data());std::uint32_t value=0;
   for(unsigned i=116;i<148;++i)value=(value<<1)|((b[i/8]>>(7-i%8))&1);
   std::printf("{\"kind\":\"voice\",\"a\":%s,\"cc\":%u,\"pi_bit\":%s,\"lcss\":%u,\"field\":%u",a?"true":"false",emb.getColorCode(),emb.getPI()?"true":"false",emb.getLCSS(),value);
   if(!a && collector.addData(b.data(),emb.getLCSS())){unsigned char lc[9]{};assert(collector.getRawData(lc));std::printf(",\"embedded_lc\":\"");hex(lc,9);std::printf("\"");}
   std::puts("}");
  }
 }
}
