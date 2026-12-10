/* Offline synthetic vectors only. No calls, network or radio access. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mbelib.h"
#include "ambeFec.h"
extern unsigned dmr_audio_abi(void);
extern void *dmr_audio_new(void);
extern void dmr_audio_free(void *);
extern int dmr_audio_decode(void *, const uint8_t *, unsigned, int16_t *, unsigned, unsigned *);

/* Independent bit schedule from pinned MMDVM-Host e7757d2 AMBEFEC.cpp.
 * GPL-2.0-or-later, Jonathan Naylor et al. Test reference only. */
static const unsigned a[24] = {0,4,8,12,16,20,24,28,32,36,40,44,
    48,52,56,60,64,68,1,5,9,13,17,21};
static const unsigned b[23] = {25,29,33,37,41,45,49,53,57,61,65,69,
    2,6,10,14,18,22,26,30,34,38,42};
static const unsigned c[25] = {46,50,54,58,62,66,70,3,7,11,15,19,
    23,27,31,35,39,43,47,51,55,59,63,67,71};
static unsigned bit(const uint8_t *air, unsigned n) {
    return (air[n/8] >> (7-n%8)) & 1;
}
static void reference_bits(const uint8_t air[9], char parameters[49]) {
    char frame[4][24] = {{0}};
    for (unsigned i=0; i<24; ++i) frame[0][23-i] = bit(air, a[i]);
    for (unsigned i=0; i<23; ++i) frame[1][22-i] = bit(air, b[i]);
    for (unsigned i=0; i<11; ++i) frame[2][10-i] = bit(air, c[i]);
    for (unsigned i=0; i<14; ++i) frame[3][13-i] = bit(air, c[11+i]);
    assert(mbe_eccAmbe3600x2450C0(frame)==0);
    mbe_demodulateAmbe3600x2450Data(frame);
    assert(mbe_eccAmbe3600x2450Data(frame,parameters)==0);
}
int main(int argc, char **argv) {
    assert(argc==2 && dmr_audio_abi()==1);
    uint8_t source[120][49], air[120][9];
    srand(73);
    for (unsigned n=0; n<120; ++n) {
        for(unsigned i=0;i<49;++i) source[n][i] = rand()&1;
        /* b0=0..63 keeps synthetic test frames in voice range. */
        source[n][0] = 0;
        ambeFecEncode(source[n],air[n]);
        char actual[49]; reference_bits(air[n],actual);
        for(unsigned i=0;i<49;++i) assert(source[n][i]==(uint8_t)actual[i]);
    }
    /* Decode the same parameter sequence through independent mbelib FEC
     * schedule, then through the recording ABI. Reset only test PRNG. */
    int16_t expected[120][160];
    mbe_parms cur,prev,enh; mbe_initMbeParms(&cur,&prev,&enh);
    srand(123);
    for(unsigned n=0;n<120;++n) {
        char parameters[49],err[128]={0};int e=0,e2=0;
        reference_bits(air[n],parameters);
        mbe_processAmbe2450Data(expected[n],&e,&e2,err,parameters,&cur,&prev,&enh,3);
    }
    void *ctx=dmr_audio_new();assert(ctx);
    srand(123);
    for(unsigned n=0;n<120;++n) {
        int16_t pcm[160];unsigned corrected=99;
        assert(dmr_audio_decode(ctx,air[n],9,pcm,160,&corrected)==0);
        assert(corrected==0 && memcmp(pcm,expected[n],sizeof(pcm))==0);
    }
    int16_t pcm[160];unsigned corrected;
    assert(dmr_audio_decode(ctx,air[0],8,pcm,160,&corrected)==-1);
    assert(dmr_audio_decode(ctx,air[0],9,pcm,159,&corrected)==-1);
    assert(dmr_audio_decode(NULL,air[0],9,pcm,160,&corrected)==-1);
    uint8_t damaged[9]; memcpy(damaged,air[0],9);
    /* Four C0 errors must be detected, never rendered as clear speech. */
    for(unsigned i=0;i<4;++i) damaged[a[i]/8] ^= 1u<<(7-a[i]%8);
    assert(dmr_audio_decode(ctx,damaged,9,pcm,160,&corrected)==1);
    for(unsigned i=0;i<160;++i)assert(pcm[i]==0);
    dmr_audio_free(ctx);
    FILE *f=fopen(argv[1],"wb");assert(f);
    assert(fwrite(air,sizeof(air),1,f)==1);assert(fclose(f)==0);
    puts("PASS: 120 independent FEC/PCM vectors, invalid ABI, four-error erasure");
    return 0;
}
