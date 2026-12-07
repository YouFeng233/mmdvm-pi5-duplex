#include "PrivacySignalling.hpp"
#include "MiAllocator.hpp"
#include "DMRFullLC.h"
#include "DMRSlotType.h"
#include "DMREMB.h"
#include "DMREmbeddedData.h"
#include "BPTC19696.h"
extern "C" {
#include "dmr/fec/dmrFec.h"
#include "dmr/call/dmr_lc.h"
#include "ambeFec.h"
}
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstring>
using namespace dmr::privacy;
void Log(unsigned int,const char*,...) {}
static bool get(const Burst& b,unsigned n){return (b[n/8]>>(7-n%8))&1;}
static void set(Burst& b,unsigned n,bool v){auto m=std::uint8_t(0x80u>>(n%8));if(v)b[n/8]|=m;else b[n/8]&=std::uint8_t(~m);}
static void putSync(Burst& b,bool voice){
 const unsigned char audio[6]={0x75,0x5f,0xd7,0xdf,0x75,0xf7},data[6]={0xdf,0xf5,0x7d,0x75,0xdf,0x5d};
 const auto* p=voice?audio:data;for(unsigned n=0;n<48;++n)set(b,108+n,(p[n/8]>>(7-n%8))&1);
}
static void sameVoice(const Burst& a,const Burst& b){for(unsigned n=0;n<264;++n)if(n<108 || n>=156)assert(get(a,n)==get(b,n));}
static std::uint32_t field(const Burst& b){std::uint32_t v=0;for(unsigned n=116;n<148;++n)v=(v<<1)|get(b,n);return v;}
static LcBytes lc(std::uint32_t target,bool group=true){
 LcBytes b={std::uint8_t(group?0:3),0,0xa4};
 for(unsigned n=0;n<3;++n){b[3+n]=target>>(16-8*n);b[6+n]=1000001>>(16-8*n);}return b;
}
static Burst payload(unsigned seed){
 Burst out{};for(unsigned i=0;i<33;++i)out[i]=seed+i*11;
 std::uint8_t frames[3][9]{};
 for(unsigned f=0;f<3;++f){std::uint8_t bits[49]{};for(unsigned i=0;i<49;++i)bits[i]=((i*7+f+seed)>>2)&1;ambeFecEncode(bits,frames[f]);}
 ambeFullBurstJoin(frames,out.data());return out;
}
static void checkFull(const LcBytes& privateBytes,std::uint8_t cc,bool terminator){
 Burst out{};assert(fullPrivateLc(privateBytes,cc,terminator,out));
 CDMRSlotType slot;slot.putData(out.data());assert(slot.getColorCode()==cc && slot.getDataType()==(terminator?2:1));
 CDMRFullLC decode;auto* decoded=decode.decode(out.data(),terminator?2:1);assert(decoded);
 LcBytes actual{};decoded->getData(actual.data());delete decoded;assert(actual==privateBytes);
 std::uint8_t bytes[12]{};dmr_lc_encode_full(privateBytes.data(),terminator?0x99:0x96,bytes);
 Burst independent{};dmrFecBptcEncode(bytes,independent.data());dmrFecSlotTypeEncode(cc,terminator?2:1,independent.data());putSync(independent,false);assert(out==independent);
}
static void checkPi(std::uint32_t mi,std::uint32_t target,std::uint8_t cc,std::uint8_t key){
 Burst out{};assert(privacyHeader(key,mi,target,cc,out));
 std::uint8_t bytes[12]{};CBPTC19696 decode;decode.decode(out.data(),bytes);
 assert(bytes[0]==0x25 && bytes[1]==0x10 && bytes[2]==key);
 assert(((std::uint32_t(bytes[3])<<24)|(std::uint32_t(bytes[4])<<16)|(std::uint32_t(bytes[5])<<8)|bytes[6])==mi);
 assert(((unsigned(bytes[7])<<16)|(unsigned(bytes[8])<<8)|bytes[9])==target);
 const auto crc=dmr_crc_ccitt(bytes,10)^0x6969;assert(bytes[10]==(crc>>8) && bytes[11]==(crc&255));
 std::uint8_t check[12]{};assert(dmrFecBptcDecode(out.data(),check)==0 && !std::memcmp(bytes,check,12));
 Burst independent{};dmr_crc16_append(bytes,0x6969);dmrFecBptcEncode(bytes,independent.data());dmrFecSlotTypeEncode(cc,0,independent.data());putSync(independent,false);assert(out==independent);
}
static void checkVoice(const LcBytes& bytes,std::uint8_t cc,std::uint8_t key){
 std::uint8_t fragments[4][4]{};dmr_emb_lc_encode(bytes.data(),fragments);CDMREmbeddedData collector;
 for(std::uint8_t n=0;n<6;++n){
  const auto input=payload(n);Burst out{},alias=input;assert(voiceSignalling(bytes,cc,key,n,input,out));sameVoice(input,out);
  assert(voiceSignalling(bytes,cc,key,n,alias,alias) && alias==out);
  auto independent=input;
  if(n==0)putSync(independent,true);
  else{
   const unsigned lcss=n==1?1:n==4?2:n==5?0:3;
   const auto emb=dmrFecEmbEncode(cc,false,lcss);
   for(unsigned i=0;i<8;++i){set(independent,108+i,(emb>>(15-i))&1);set(independent,148+i,(emb>>(7-i))&1);}
   const auto value=n==5?dmrFecPrivacyField(0x25,key):0;
   for(unsigned i=0;i<32;++i)set(independent,116+i,n==5?((value>>(31-i))&1):((fragments[n-1][i/8]>>(7-i%8))&1));
   CDMREMB unpack;unpack.putData(out.data());assert(unpack.getColorCode()==cc && !unpack.getPI() && unpack.getLCSS()==lcss);
   if(n<5){const bool done=collector.addData(out.data(),lcss);assert(done==(n==4));}
   else assert(field(out)==value);
  }
  assert(out==independent);
 }
 LcBytes got{};assert(collector.getRawData(got.data()) && got==bytes);
}
int main(int argc,char** argv){
 assert(argc==2);unsigned cases=0;
 for(std::uint8_t cc=0;cc<16;++cc)for(auto target:{1u,91u,46001u,0xffffffu})for(bool group:{false,true})for(auto id:{0u,1u,255u}){
  const auto input=lc(target,group);LcBytes encrypted{},alias=input;assert(privateLc(input,encrypted));
  assert(encrypted[0]==input[0] && encrypted[1]==0x10 && encrypted[2]==(input[2]|0x40));
  assert(std::equal(input.begin()+3,input.end(),encrypted.begin()+3));assert(privateLc(alias,alias) && alias==encrypted);
  checkFull(encrypted,cc,false);checkFull(encrypted,cc,true);checkPi(0xcd6554e0,target,cc,id);checkVoice(encrypted,cc,id);++cases;
 }
 for(unsigned flco=4;flco<=7;++flco){LcBytes auxiliary{};for(unsigned i=0;i<9;++i)auxiliary[i]=i*19+flco;auxiliary[0]=flco;checkVoice(auxiliary,12,1);}
 LcBytes prepared{};assert(privateLc(lc(91),prepared));Burst golden{};assert(voiceSignalling(prepared,12,1,5,payload(3),golden));assert(field(golden)==0x44428881);
 // Compose actual persistent reservations, privacy headers, cipher and signaling.
 Key key{};for(unsigned i=0;i<32;++i)key[i]=i;MiReservation reservations[2]{};
 assert(reserveMi(argv[1],key,3,reservations[0]));assert(reserveMi(argv[1],key,5,reservations[1]));
 assert(reservations[0].offset==0 && reservations[1].offset==3 && reservations[1].mi==advanceMi(reservations[0].mi,3));
 for(unsigned slot=0;slot<2;++slot){
  LcBytes call{};assert(privateLc(lc(slot?46001:91),call));checkFull(call,12,false);checkPi(reservations[slot].mi,slot?46001:91,12,1);
  for(unsigned sf=0;sf<2;++sf)for(std::uint8_t n=0;n<6;++n){
   Position position{};assert(burstPosition(reservations[slot],sf,n,position));const auto clear=payload(sf+n+slot);Burst cipher{},wire{},decoded{};
   assert(encryptBurst(key,position,clear,cipher));assert(voiceSignalling(call,12,1,n,cipher,wire));sameVoice(cipher,wire);
   assert(transformBurst(key,position,wire,decoded));
   std::uint8_t original[3][9]{},actual[3][9]{};ambeFullBurstSplit(clear.data(),original);ambeFullBurstSplit(decoded.data(),actual);
   for(unsigned f=0;f<3;++f)for(unsigned i=0;i<9;++i)assert(((original[f][i]^actual[f][i])&(i>=7?0xee:0xff))==0);
  }
  checkFull(call,12,true);
 }
 // Reject already-private and non-voice input and invalid public fields.
 LcBytes zero{},outLc{};assert(!privateLc(prepared,outLc) && outLc==zero);
 auto invalid=lc(91);invalid[0]=4;assert(!privateLc(invalid,outLc) && outLc==zero);
 Burst out{};out.fill(0xaa);assert(!privacyHeader(1,0,91,12,out) && out==Burst{});
 for(auto target:{0u,0x1000000u})assert(!privacyHeader(1,1,target,12,out) && out==Burst{});
 assert(!privacyHeader(1,1,91,16,out) && out==Burst{});
 assert(!fullPrivateLc(lc(91),12,false,out) && out==Burst{});
 assert(!voiceSignalling(prepared,12,1,6,payload(0),out) && out==Burst{});
 assert(!voiceSignalling(prepared,16,1,0,payload(0),out) && out==Burst{});
 assert(cases==384);
 std::puts("{\"passed\":true,\"colour_address_group_key_combinations\":384,\"full_lc_bursts_cross_checked\":768,\"pi_headers_cross_checked\":384,\"voice_bursts_cross_checked\":2304,\"auxiliary_talker_alias_lcs\":4,\"golden_burst_f_field\":\"44428881\",\"emb_pi_kept_false\":true,\"voice_payload_preserved\":true,\"two_reserved_calls_cipher_signalling_roundtrip\":true,\"invalid_inputs_clear_output\":true}");
}
