// Experimental final RF queue adapter, configured explicitly; default disabled.
#pragma once
#include "PrivacySignalling.hpp"
#include "MiAllocator.hpp"
#include <string>
namespace dmr::privacy {
using HostFrame=std::array<std::uint8_t,35>;
struct QueueResult { std::array<HostFrame,8> frames{};unsigned count=0;const char* error=nullptr; };
class QueueCipher {
public:
    QueueCipher()=default;
    ~QueueCipher();
    QueueCipher(const QueueCipher&)=delete;QueueCipher& operator=(const QueueCipher&)=delete;
    void configure(bool required,const std::string& keyFile,const std::string& directory,unsigned cc,unsigned timeout) noexcept;
    void reset() noexcept;
    void abort() noexcept;
    bool enabled() const noexcept{return required_;}
    bool available() const noexcept{return valid_;}
    QueueResult filter(const HostFrame& input,const LcBytes& call,const LcBytes* auxiliary=nullptr) noexcept;
private:
    bool required_=false,valid_=false,ready_=false,started_=false,failed_=false;
    Key key_{};std::uint8_t keyId_=0,cc_=0,next_=0;
    unsigned capacity_=0;std::uint32_t sf_=0;
    std::string directory_;LcBytes call_{},embedded_{};MiReservation reservation_{};
    bool begin(const LcBytes& call) noexcept;
    bool voice(const Burst& clear,std::uint8_t tag,QueueResult& result) noexcept;
    void append(const Burst& bytes,std::uint8_t tag,QueueResult& result) noexcept;
    QueueResult reject(const char* reason) noexcept;
};
}
