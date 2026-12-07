// Experimental per-key, cross-process MI reservation. Not installed in the radio runtime.
#pragma once
#include "BurstCipher.hpp"
#include <string>
namespace dmr::privacy {
constexpr std::uint64_t MiPeriod=0xffffffffULL;
struct MiReservation {
    std::uint32_t mi=0,superframes=0;
    std::uint64_t offset=0;
};
// 32 LFSR steps per word; logarithmic jump, including full-period test positions.
std::uint32_t advanceMi(std::uint32_t word,std::uint64_t positions) noexcept;
// Reserve an entire bounded call before using any of its positions. The private
// directory must have an existing parent. It is created 0700 if missing. State
// commits are authenticated and fsynced before success; errors clear output.
// All slots/processes using one key must share this directory and this API.
bool reserveMi(const std::string& directory,const Key& key,std::uint32_t superframes,MiReservation& output) noexcept;
bool burstPosition(const MiReservation& reservation,std::uint32_t superframe,std::uint8_t burst,Position& output) noexcept;
}
