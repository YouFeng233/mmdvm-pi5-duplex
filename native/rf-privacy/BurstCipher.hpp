// Experimental DMRA AES-256 voice primitive. Not connected to the radio runtime.
#pragma once
#include <array>
#include <cstdint>
namespace dmr::privacy {
using Key = std::array<std::uint8_t,32>;
using Iv = std::array<std::uint8_t,16>;
using Keystream = std::array<std::uint8_t,21>;
using Burst = std::array<std::uint8_t,33>;
struct Position { std::uint32_t mi; std::uint32_t superframe; std::uint8_t burst; };
constexpr std::uint32_t MaxSuperframes = 8192;
// Positions must come from a durably reserved per-key sequence. This primitive
// does not allocate MIs, store keys, construct PI/LC, or enable transmissions.
bool makeIv(std::uint32_t mi,std::uint32_t superframe,Iv& output) noexcept;
bool burstKeystream(const Key& key,const Iv& iv,std::uint8_t burst,Keystream& output) noexcept;
// Symmetric parameter-bit transform, with FEC decode/re-encode. Leaves the 48
// sync/EMB bits intact. False clears output; input/output aliasing is supported.
bool transformBurst(const Key& key,Position position,const Burst& input,Burst& output) noexcept;
// TX transform plus embedded next-superframe MI nibbles. These replace four
// unprotected speech bits in each AMBE frame, as in the reference capture.
bool encryptBurst(const Key& key,Position position,const Burst& input,Burst& output) noexcept;
}
