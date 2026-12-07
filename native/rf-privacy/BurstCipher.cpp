// SPDX-License-Identifier: MIT
// DMRA layout and late-entry signaling adapted from RadioFoundry, fixed commit
// a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783, Copyright (c) 2026 The RadioFoundry Authors.
// See vendor/radiofoundry-ambe/LICENSE. AES is provided by OpenSSL EVP.
#include "BurstCipher.hpp"
extern "C" {
#include "ambeFec.h"
}
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <algorithm>
#include <memory>
namespace dmr::privacy {
namespace {
template<std::size_t N> struct Scratch {
    std::array<std::uint8_t,N> bytes{};
    ~Scratch() { OPENSSL_cleanse(bytes.data(),N); }
};
std::uint32_t nextWord(std::uint32_t word) noexcept {
    for (unsigned i=0;i<32;++i) {
        auto parity=word & 0x80200003u;
        parity^=parity>>16;parity^=parity>>8;parity^=parity>>4;
        parity^=parity>>2;parity^=parity>>1;
        word=(word<<1)|(parity&1u);
    }
    return word;
}
void insertLateEntry(const Iv& iv,std::uint8_t index,std::uint8_t frames[3][9]) noexcept {
    const std::uint32_t mi=(std::uint32_t(iv[4])<<24)|(std::uint32_t(iv[5])<<16)|
        (std::uint32_t(iv[6])<<8)|iv[7];
    std::uint8_t crc=0;
    for (int bit=31;bit>=0;--bit) {
        const auto feedback=((mi>>bit)^(crc>>3))&1u;
        crc=((crc<<1)&15)^(feedback?3:0);
    }
    const std::uint16_t data[3]={std::uint16_t(mi>>20),std::uint16_t((mi>>8)&0xfff),
        std::uint16_t(((mi&0xff)<<4)|(crc^15))};
    for (unsigned f=0;f<3;++f) {
        unsigned parity=data[f]&0xdc;
        parity^=parity>>4;parity^=parity>>2;parity^=parity>>1;
        const auto word=ambeGolay24Encode(data[f])^((parity&1u)*0x201u);
        const auto nibble=word>>(4*(5-index));
        frames[f][8]=(frames[f][8]&0xee)|((nibble>>3)&1)|((nibble&4)<<2);
        frames[f][7]=(frames[f][7]&0xee)|((nibble>>1)&1)|((nibble&1)<<4);
    }
}
}
bool makeIv(std::uint32_t mi,std::uint32_t sf,Iv& output) noexcept {
    output.fill(0);
    if (!mi || sf>=MaxSuperframes) return false;
    auto word=mi;
    for (std::uint32_t i=0;i<sf;++i) word=nextWord(word);
    for (unsigned i=0;i<4;++i) {
        output[4*i]=word>>24;output[4*i+1]=word>>16;
        output[4*i+2]=word>>8;output[4*i+3]=word;
        word=nextWord(word);
    }
    return true;
}
bool burstKeystream(const Key& key,const Iv& iv,std::uint8_t index,Keystream& output) noexcept {
    output.fill(0);
    if (index>=6) return false;
    std::unique_ptr<EVP_CIPHER_CTX,decltype(&EVP_CIPHER_CTX_free)> ctx(EVP_CIPHER_CTX_new(),EVP_CIPHER_CTX_free);
    if (!ctx || EVP_EncryptInit_ex(ctx.get(),EVP_aes_256_ofb(),nullptr,key.data(),iv.data())!=1 ||
        EVP_CIPHER_CTX_set_padding(ctx.get(),0)!=1) return false;
    constexpr unsigned MaximumBytes=16+6*21;
    const unsigned offset=16+unsigned(index)*21,needed=offset+21;
    std::array<std::uint8_t,MaximumBytes> zeros{};
    Scratch<MaximumBytes+EVP_MAX_BLOCK_LENGTH> stream;
    int written=0,final=0;
    if (EVP_EncryptUpdate(ctx.get(),stream.bytes.data(),&written,zeros.data(),needed)!=1 ||
        written!=int(needed) || EVP_EncryptFinal_ex(ctx.get(),stream.bytes.data()+written,&final)!=1 || final!=0) return false;
    std::copy_n(stream.bytes.begin()+offset,21,output.begin());
    return true;
}
bool transformBurst(const Key& key,Position pos,const Burst& input,Burst& output) noexcept {
    Scratch<33> work;std::copy(input.begin(),input.end(),work.bytes.begin());
    output.fill(0);
    Iv iv{};Scratch<21> ks;
    if (pos.burst>=6 || !makeIv(pos.mi,pos.superframe,iv) || !burstKeystream(key,iv,pos.burst,ks.bytes)) return false;
    std::uint8_t frames[3][9]{};
    ambeFullBurstSplit(work.bytes.data(),frames);
    for (unsigned f=0;f<3;++f) {
        Scratch<49> bits;ambe_fec_result_t result{};
        ambeFecDecode(frames[f],bits.bytes.data(),&result);
        if (result.c0_failed) { OPENSSL_cleanse(frames,sizeof(frames));return false; }
        for (unsigned bit=0;bit<49;++bit) bits.bytes[bit]^=(ks.bytes[f*7+bit/8]>>(7-bit%8))&1;
        ambeFecEncode(bits.bytes.data(),frames[f]);
    }
    ambeFullBurstJoin(frames,work.bytes.data());
    OPENSSL_cleanse(frames,sizeof(frames));
    output=work.bytes;
    return true;
}
bool encryptBurst(const Key& key,Position pos,const Burst& input,Burst& output) noexcept {
    if (!transformBurst(key,pos,input,output)) return false;
    Iv iv{};
    if (!makeIv(pos.mi,pos.superframe,iv)) { output.fill(0);return false; }
    std::uint8_t frames[3][9]{};
    ambeFullBurstSplit(output.data(),frames);insertLateEntry(iv,pos.burst,frames);
    ambeFullBurstJoin(frames,output.data());OPENSSL_cleanse(frames,sizeof(frames));
    return true;
}
}
