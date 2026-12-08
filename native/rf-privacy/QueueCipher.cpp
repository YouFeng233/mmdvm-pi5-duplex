// SPDX-License-Identifier: MIT
#include "QueueCipher.hpp"
#include "DMRDefines.h"
#include "DMRSlotType.h"
#include "DMRFullLC.h"
#include <openssl/crypto.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <algorithm>
#include <cerrno>
#include <cstring>
namespace dmr::privacy {
namespace {
constexpr unsigned char KeyMagic[8]={'D','M','R','A','E','S','1','\n'};
bool loadKey(const std::string& path,Key& key,std::uint8_t& id) noexcept {
    if(path.empty() || path[0]!='/')return false;
    // A misconfigured FIFO must not wait for a writer before the type check.
    const int fd=::open(path.c_str(),O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);if(fd<0)return false;
    struct stat st{};std::array<unsigned char,41> bytes{};bool ok=false;
    if(::fstat(fd,&st)==0 && S_ISREG(st.st_mode) && st.st_uid==::geteuid() &&
       (st.st_mode&0777)==0600 && st.st_nlink==1 && st.st_size==41) {
        unsigned done=0;
        while(done<bytes.size()) {
            const auto count=::read(fd,bytes.data()+done,bytes.size()-done);
            if(count<0 && errno==EINTR)continue;
            if(count<=0)break;
            done+=count;
        }
        if(done==bytes.size() && !std::memcmp(bytes.data(),KeyMagic,8)) {
            id=bytes[8];std::copy_n(bytes.begin()+9,32,key.begin());ok=true;
        }
    }
    ::close(fd);OPENSSL_cleanse(bytes.data(),bytes.size());return ok;
}
bool sync(const Burst& b,const unsigned char* pattern) noexcept {
    for(unsigned i=0;i<48;++i)if(((b[(108+i)/8]>>(7-(108+i)%8))&1)!=((pattern[i/8]>>(7-i%8))&1))return false;
    return true;
}
constexpr unsigned char DataSync[6]={0xdf,0xf5,0x7d,0x75,0xdf,0x5d};
constexpr unsigned char AudioSync[6]={0x75,0x5f,0xd7,0xdf,0x75,0xf7};
}
QueueCipher::~QueueCipher(){OPENSSL_cleanse(key_.data(),key_.size());}
void QueueCipher::configure(bool required,const std::string& file,const std::string& directory,unsigned cc,unsigned timeout) noexcept {
    reset();OPENSSL_cleanse(key_.data(),key_.size());required_=required;valid_=false;
    try {
        directory_=directory;cc_=cc;
        const std::uint64_t budget=(std::uint64_t(timeout)*1000+359)/360+2;
        if(!required)return;
        if(cc>15 || !timeout || budget>MaxSuperframes)return;
        capacity_=budget;valid_=loadKey(file,key_,keyId_);
    }catch(...){valid_=false;OPENSSL_cleanse(key_.data(),key_.size());}
}
void QueueCipher::reset() noexcept {ready_=false;started_=false;failed_=false;sf_=0;next_=0;reservation_={};call_={};embedded_={};}
void QueueCipher::abort() noexcept {failed_=true;}
bool QueueCipher::begin(const LcBytes& call) noexcept {
    if(!valid_ || !privateLc(call,call_) || !reserveMi(directory_,key_,capacity_,reservation_))return false;
    ready_=true;embedded_=call_;return true;
}
void QueueCipher::append(const Burst& bytes,std::uint8_t tag,QueueResult& result) noexcept {
    if(result.count>=result.frames.size()){result.error="output capacity";return;}
    auto& frame=result.frames[result.count++];frame[0]=tag;frame[1]=0;
    std::copy(bytes.begin(),bytes.end(),frame.begin()+2);
}
bool QueueCipher::voice(const Burst& clear,std::uint8_t tag,QueueResult& result) noexcept {
    Position p{};Burst encrypted{},output{};
    if(!burstPosition(reservation_,sf_,next_,p) || !encryptBurst(key_,p,clear,encrypted) ||
       !voiceSignalling(embedded_,cc_,keyId_,next_,encrypted,output))return false;
    append(output,tag,result);if(result.error)return false;
    if(++next_==6){next_=0;++sf_;}return true;
}
QueueResult QueueCipher::reject(const char* reason) noexcept {
    QueueResult result{};
    if(!failed_)result.error=reason;
    failed_=true;return result;
}
QueueResult QueueCipher::filter(const HostFrame& input,const LcBytes& call,const LcBytes* auxiliary) noexcept {
    QueueResult result{};
    if(!required_){result.frames[0]=input;result.count=1;return result;}
    try {
        Burst bytes{};std::copy_n(input.begin()+2,33,bytes.begin());
        const bool data=sync(bytes,DataSync),audio=sync(bytes,AudioSync);
        if(data) {
            CDMRSlotType type;type.putData(bytes.data());
            const auto kind=type.getDataType();
            if(kind==DT_IDLE){result.frames[0]=input;result.count=1;return result;}
            if(failed_)return result;
            if(kind==DT_VOICE_LC_HEADER) {
                if(!ready_ && !begin(call))return reject("key, LC or durable reservation");
                Burst header{};if(!fullPrivateLc(call_,cc_,false,header))return reject("LC encoding");
                append(header,input[0],result);return result;
            }
            if(kind==DT_TERMINATOR_WITH_LC) {
                if(!ready_)return reject("terminator without call");
                Burst end{};if(!fullPrivateLc(call_,cc_,true,end))return reject("terminator encoding");
                append(end,input[0],result);return result;
            }
            return reject(kind==DT_VOICE_PI_HEADER?"encrypted input unsupported":"non-voice input unsupported");
        }
        if(failed_)return result;
        if(!ready_)return reject("voice without call");
        if(!started_ && !audio)return result; // Mid-call entry starts at the next A.
        Burst silence{};std::copy_n(DMR_SILENCE_DATA+2,33,silence.begin());
        if(audio) {
            // Complete the emitted RF superframe before accepting an early A.
            while(next_)if(!voice(silence,input[0],result))return reject("voice budget or encoding");
            embedded_=call_;
            if(auxiliary && (((*auxiliary)[0]&0x3f)!=0) && (((*auxiliary)[0]&0x3f)!=3))embedded_=*auxiliary;
            if(!started_) {
                Burst pi{};const auto target=(unsigned(call_[3])<<16)|(unsigned(call_[4])<<8)|call_[5];
                if(!privacyHeader(keyId_,reservation_.mi,target,cc_,pi))return reject("PI encoding");
                append(pi,input[0],result);started_=true;
            }
        } else if(next_==0) {
            // If the upstream concealment omitted A, generate encrypted A first.
            embedded_=call_;
            if(auxiliary && (((*auxiliary)[0]&0x3f)!=0) && (((*auxiliary)[0]&0x3f)!=3))embedded_=*auxiliary;
            if(!voice(silence,input[0],result))return reject("voice budget or encoding");
        }
        if(!audio && next_==1) {
            embedded_=call_;
            if(auxiliary && (((*auxiliary)[0]&0x3f)!=0) && (((*auxiliary)[0]&0x3f)!=3))embedded_=*auxiliary;
        }
        if(!voice(bytes,input[0],result))return reject("voice budget or encoding");
        return result;
    }catch(...){return reject("conversion exception");}
}
}
