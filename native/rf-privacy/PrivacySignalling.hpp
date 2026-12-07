// Experimental Host-codec adapter. Not connected to the radio runtime.
#pragma once
#include "BurstCipher.hpp"
namespace dmr::privacy {
using LcBytes=std::array<std::uint8_t,9>;
// Accept plaintext voice LC, preserve call flags/addresses, set FID 0x10 and SO 0x40.
// Already-private or non-voice LC is rejected, avoiding accidental double encryption.
bool privateLc(const LcBytes& input,LcBytes& output) noexcept;
bool fullPrivateLc(const LcBytes& lc,std::uint8_t colorCode,bool terminator,Burst& output) noexcept;
bool privacyHeader(std::uint8_t keyId,std::uint32_t mi,std::uint32_t target,std::uint8_t colorCode,Burst& output) noexcept;
// Rewrite only the center 48 bits. The prepared 9-byte embedded payload can be
// private voice LC or an auxiliary LC such as Talker Alias. A gets BS audio sync;
// B-E get LC fragments, F gets algorithm/key ID. EMB PI is not a privacy flag.
bool voiceSignalling(const LcBytes& embedded,std::uint8_t colorCode,std::uint8_t keyId,std::uint8_t index,const Burst& input,Burst& output) noexcept;
}
