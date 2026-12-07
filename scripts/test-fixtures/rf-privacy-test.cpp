// Test-only keys and vectors are generated from the hash-verified MIT reference.
#include "BurstCipher.hpp"
extern "C" {
#include "ambeFec.h"
#include "dmr/dmrAes.h"
#include "dmr/call/dmr_call.h"
}
#include "capture-vectors.hpp"
#include <openssl/evp.h>
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstring>
using namespace dmr::privacy;
static void hex(const char* s,std::uint8_t* out,unsigned n) {
    for (unsigned i=0;i<n;++i) { unsigned value;assert(std::sscanf(s+2*i,"%2x",&value)==1);out[i]=value; }
}
static bool bit(const Burst& b,unsigned n) { return (b[n/8]>>(7-n%8))&1; }
static Burst plain(unsigned seed) {
    Burst b{};for (unsigned n=0;n<b.size();++n)b[n]=n*13+seed;
    std::uint8_t frames[3][9]{};
    for (unsigned f=0;f<3;++f) {
        std::uint8_t bits[49]{};
        for (unsigned n=0;n<49;++n)bits[n]=((n*7+f*3+seed)>>2)&1;
        ambeFecEncode(bits,frames[f]);
    }
    ambeFullBurstJoin(frames,b.data());return b;
}
static void centerUnchanged(const Burst& a,const Burst& b) {
    for (unsigned n=108;n<156;++n)assert(bit(a,n)==bit(b,n));
}
static unsigned lateBits(const Burst& b) {
    std::uint8_t f[3][9]{};ambeFullBurstSplit(b.data(),f);unsigned value=0;
    for (auto& frame:f)value=(value<<4)|((frame[8]&1)<<3)|((frame[8]&16)>>2)|((frame[7]&1)<<1)|((frame[7]&16)>>4);
    return value;
}
int main() {
    // FIPS-197 C.3 AES-256 known-answer check on the selected EVP backend.
    Key fipsKey{};for (unsigned i=0;i<32;++i)fipsKey[i]=i;
    std::uint8_t pt[16]{},want[16]{},ct[32]{};
    hex("00112233445566778899aabbccddeeff",pt,16);
    hex("8ea2b7ca516745bfeafc49904b496089",want,16);
    auto* ctx=EVP_CIPHER_CTX_new();assert(ctx);
    assert(EVP_EncryptInit_ex(ctx,EVP_aes_256_ecb(),nullptr,fipsKey.data(),nullptr)==1);
    assert(EVP_CIPHER_CTX_set_padding(ctx,0)==1);int n=0,last=0;
    assert(EVP_EncryptUpdate(ctx,ct,&n,pt,16)==1 && n==16);
    assert(EVP_EncryptFinal_ex(ctx,ct+n,&last)==1 && last==0);EVP_CIPHER_CTX_free(ctx);
    assert(std::memcmp(ct,want,16)==0);
    Key key{};hex(CaptureKey,key.data(),32);
    // Independently fixed IV words, not a comparison against an identical copy.
    Iv iv{},expected{};assert(makeIv(0xCD6554E0,2,iv));
    hex("899C283D2190A62282D6E6E1170A8391",expected.data(),16);assert(iv==expected);
    aes256_ctx_t aes;aes256Init(&aes,key.data());
    unsigned cases=0;
    for (auto mi:{1u,0x12345678u,0xCD6554E0u})
    for (auto sf:{0u,2u,17u,8191u})
    for (std::uint8_t index=0;index<6;++index) {
        Position pos{mi,sf,index};assert(makeIv(mi,sf,iv));
        Iv refIv{};dmrAesIv(mi,sf,refIv.data());assert(iv==refIv);
        Keystream ks{},refKs{};assert(burstKeystream(key,iv,index,ks));
        dmrAesBurstKeystream(&aes,iv.data(),index,refKs.data());assert(ks==refKs);
        const auto input=plain(index+sf);Burst encrypted{},decrypted{},alias=input;
        assert(transformBurst(key,pos,input,encrypted));assert(input!=encrypted);
        centerUnchanged(input,encrypted);
        assert(transformBurst(key,pos,encrypted,decrypted));assert(decrypted==input);
        assert(transformBurst(key,pos,alias,alias));assert(alias==encrypted);
        // Full TX output, including late entry, against the separate AES reference.
        dmrAesState_t st;dmrAesStateInit(&st);assert(dmrAesSetKey(&st,0,0x25,1,key.data()));
        dmrAesSeq_t seq;dmrAesSeqInit(&seq);seq.tx_mi=mi;seq.left=8192;st.seq=&seq;
        dmr_crypt_pos rp{};rp.alg=0x25;rp.key_id=1;rp.mi=mi;rp.superframe=sf;rp.voice_index=index;
        std::uint8_t frames[3][9]{},packed[27]{};ambeFullBurstSplit(input.data(),frames);
        ambeBurstJoin(frames,packed);assert(dmrAesCallHook(packed,&rp,true,&st));
        ambeBurstSplit(packed,frames);auto reference=input;ambeFullBurstJoin(frames,reference.data());
        assert(encryptBurst(key,pos,input,encrypted));assert(encrypted==reference);centerUnchanged(input,encrypted);
        alias=input;assert(encryptBurst(key,pos,alias,alias));assert(alias==encrypted);
        assert(transformBurst(key,pos,encrypted,decrypted));
        std::uint8_t original[3][9]{};ambeFullBurstSplit(input.data(),original);ambeFullBurstSplit(decrypted.data(),frames);
        for (unsigned f=0;f<3;++f)for (unsigned n=0;n<9;++n)
            assert(((frames[f][n]^original[f][n])&(n>=7?0xee:0xff))==0);
        ++cases;
    }
    // Captured encrypted speech, with the original independent checksum retained.
    std::uint64_t fnv=0xcbf29ce484222325ULL;unsigned silent=0,captured=0;
    for (const auto* cap:CaptureBursts) {
        std::uint8_t packed[27]{},frames[3][9]{};hex(cap,packed,27);ambeBurstSplit(packed,frames);
        auto input=plain(captured);ambeFullBurstJoin(frames,input.data());Burst decoded{};
        assert(transformBurst(key,{0xCD6554E0,captured/6,std::uint8_t(captured%6)},input,decoded));
        ambeFullBurstSplit(decoded.data(),frames);
        for (auto& frame:frames) {
            std::uint8_t bits[49]{};ambeFecDecode(frame,bits,nullptr);std::uint64_t value=0;
            for (auto v:bits)value=(value<<1)|v;
            silent+=(value>>44)==0x1f;
            for (unsigned n=0;n<7;++n)fnv=(fnv^((value>>(8*n))&0xff))*0x100000001b3ULL;
        }
        ++captured;
    }
    assert(captured==28 && silent==79 && fnv==0xBB8C46718CBBEF0DULL);
    struct LateVector { std::uint32_t mi,sf;unsigned want[6]; };
    const LateVector late[]={
        {0xDEA24DE5,6,{0xD2E,0x1E9,0x8CC,0x302,0x5BC,0xB7A}},
        {0x9941001C,4,{0xB29,0xC69,0x373,0xBFA,0x37A,0xFE9}},
        {0xCD6554E0,1,{0x8C3,0x92D,0x983,0xB36,0xE42,0x44C}}};
    for (const auto& v:late)for (std::uint8_t i=0;i<6;++i) {
        Burst out{};assert(encryptBurst(key,{v.mi,v.sf,i},plain(i),out));assert(lateBits(out)==v.want[i]);
    }
    const auto input=plain(7);Burst out{};
    for (Position bad: {Position{0,0,0},Position{1,8192,0},Position{1,0xffffffff,0},Position{1,0,6},Position{1,0,255}}) {
        out.fill(0xaa);assert(!encryptBurst(key,bad,input,out));assert(out==Burst{});
    }
    // Four errors in extended Golay C0 are detectable; do not emit a partial/plain burst.
    std::uint8_t frames[3][9]{};ambeFullBurstSplit(input.data(),frames);
    for (unsigned n=0;n<4;++n) { auto pos=ambeAirBitOfSeq(n);frames[0][pos/8]^=1u<<(7-pos%8); }
    auto damaged=input;ambeFullBurstJoin(frames,damaged.data());
    out.fill(0xaa);assert(!encryptBurst(key,{1,0,0},damaged,out));assert(out==Burst{});
    std::puts("{\"passed\":true,\"fips197_aes256_vector\":true,\"cross_implementation_positions\":72,\"captured_bursts\":28,\"captured_silent_frames\":79,\"late_entry_vectors\":18,\"middle_48_bits_preserved\":true,\"aliasing_verified\":true,\"invalid_positions_clear_output\":true,\"uncorrectable_fec_rejected\":true,\"plain_parameter_roundtrip\":true}");
}
