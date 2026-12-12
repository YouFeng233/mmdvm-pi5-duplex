// SPDX-License-Identifier: GPL-2.0-or-later
// Pinned OpenDMR speech analysis. DMR channel coding with the inverse of
// the 49-bit parameter map in mbelib/ambe3600x2450.c (b0..b8).
#include <initializer_list>
#include <cstdint>
#include "encoder/mbeenc.h"
#include <new>

extern "C" MBEEncoder* lab_create() {
    auto *encoder = new (std::nothrow) MBEEncoder();
    if (encoder) {
        encoder->set_dmr_mode();
        encoder->set_gain_adjust(1.0f);
    }
    return encoder;
}

extern "C" void lab_destroy(MBEEncoder *encoder) {
    delete encoder;
}

static unsigned golay(unsigned info) {
    unsigned r = info << 11;
    for (int n=11; n>=0; --n)
        if ((r>>(n+11))&1) r ^= 0xc75u << n;
    return (info<<11) | r;
}

extern "C" bool lab_encode(MBEEncoder *encoder, const int16_t *pcm, uint8_t *air) {
    if (!encoder || !pcm || !air) return false;
    int b[9] = {};
    encoder->encode_dmr_params(pcm, b);
    uint8_t packed[7] = {};
    unsigned pos = 0;
    auto put = [&](unsigned value, int count) {
        for (int bit=count-1; bit>=0; --bit,++pos)
            packed[pos/8] |= ((value>>bit)&1u) << (7-pos%8);
    };
    const int high[] = {4,4,4,8,4,4,3,3,1};
    const int low[]  = {3,1,1,1,3,1,1,1,2};
    for (int i=0; i<9; ++i) put(unsigned(b[i])>>low[i], high[i]);
    for (int i : {1,2,0,3,4,5,6,7,8}) put(b[i], low[i]);
    if (pos!=49) return false;
    // The pinned helper's whitening table disagrees with MMDVM. Generate
    // the 23 bits directly and interleave all three blocks in air order.
    unsigned u0 = (packed[0]<<4) | (packed[1]>>4);
    unsigned u1 = ((packed[1]&15)<<8) | packed[2];
    unsigned a = golay(u0);
    a = (a<<1) | __builtin_parity(a);
    unsigned state = 16*u0, mask = 0;
    for (int i=0; i<23; ++i) {
        state = (173*state+13849) & 65535;
        mask = (mask<<1) | (state>>15);
    }
    unsigned bb = golay(u1)^mask;
    for (int i=0; i<9; ++i) air[i]=0;
    for (unsigned k=0; k<72; ++k) {
        unsigned i = (k%18)*4 + k/18;
        unsigned bit = k<24 ? a>>(23-k) : k<47 ? bb>>(46-k)
                     : packed[(k-23)/8] >> (7-(k-23)%8);
        air[i/8] |= (bit&1) << (7-i%8);
    }
    return true;
}
