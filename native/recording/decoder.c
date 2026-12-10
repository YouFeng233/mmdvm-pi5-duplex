// SPDX-License-Identifier: GPL-2.0-or-later
/* DMR recording decoder ABI. No socket, forwarding or privacy operations. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "mbelib.h"
#include "ambeFec.h"
#define API __attribute__((visibility("default")))
typedef struct { mbe_parms current, previous, enhanced; } decoder;
API unsigned dmr_audio_abi(void) { return 1; }
API void *dmr_audio_new(void) {
    decoder *state = calloc(1, sizeof(*state));
    if (state) mbe_initMbeParms(&state->current, &state->previous, &state->enhanced);
    return state;
}
API void dmr_audio_free(void *state) { free(state); }
/* One 72-bit air frame -> 160 mono signed PCM samples.
 * 0 = decoded, 1 = uncorrectable C0 (silence), -1 = bad ABI.
 * Caller serializes calls; mbelib's noise PRNG is process-global. */
API int dmr_audio_decode(void *opaque, const uint8_t *frame, unsigned length,
                         int16_t *pcm, unsigned samples, unsigned *corrected) {
    if (!opaque || !frame || !pcm || length != 9 || samples != 160 || !corrected)
        return -1;
    decoder *state = opaque;
    uint8_t bits[49];
    ambe_fec_result_t fec;
    ambeFecDecode(frame, bits, &fec);
    *corrected = fec.errors;
    if (fec.c0_failed) {
        memset(pcm, 0, 160 * sizeof(*pcm));
        return 1;
    }
    char parameters[49], errors[128] = {0};
    for (unsigned i = 0; i < 49; ++i) parameters[i] = (char)bits[i];
    int c0 = fec.c0_errors, total = fec.errors;
    mbe_processAmbe2450Data(pcm, &c0, &total, errors, parameters,
                            &state->current, &state->previous, &state->enhanced, 3);
    return 0;
}
