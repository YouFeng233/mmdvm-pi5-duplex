// SPDX-License-Identifier: MIT
#include "MiAllocator.hpp"
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>
#include <openssl/rand.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstring>
#include <cstdio>
namespace dmr::privacy {
namespace {
struct Fd {
    int value;
    explicit Fd(int fd):value(fd) {}
    ~Fd() { if(value>=0)::close(value); }
    Fd(const Fd&)=delete;Fd& operator=(const Fd&)=delete;
};
std::uint32_t step(std::uint32_t word) noexcept {
    for(unsigned i=0;i<32;++i) {
        auto p=word&0x80200003u;p^=p>>16;p^=p>>8;p^=p>>4;p^=p>>2;p^=p>>1;
        word=(word<<1)|(p&1u);
    }
    return word;
}
using Matrix=std::array<std::uint32_t,32>;
std::uint32_t applyMatrix(const Matrix& m,std::uint32_t word) noexcept {
    std::uint32_t result=0;
    for(unsigned i=0;i<32;++i)if(word&(1u<<i))result^=m[i];
    return result;
}
bool privateFile(int fd,mode_t permissions,off_t size=-1) noexcept {
    struct stat st{};
    return ::fstat(fd,&st)==0 && S_ISREG(st.st_mode) && st.st_uid==::geteuid() &&
        (st.st_mode&0777)==permissions && st.st_nlink==1 && (size<0 || st.st_size==size);
}
bool readBytes(int fd,unsigned char* data,std::size_t count) noexcept {
    std::size_t done=0;
    while(done<count) {
        auto n=::pread(fd,data+done,count-done,done);
        if(n<0 && errno==EINTR)continue;
        if(n<=0)return false;
        done+=n;
    }
    return true;
}
bool writeBytes(int fd,const unsigned char* data,std::size_t count) noexcept {
    std::size_t done=0;
    while(done<count) {
        auto n=::write(fd,data+done,count-done);
        if(n<0 && errno==EINTR)continue;
        if(n<=0)return false;
        done+=n;
    }
    return true;
}
int openDirectory(const std::string& path) {
    if(path.empty() || path[0]!='/' || path.back()=='/')return -1;
    const auto slash=path.find_last_of('/');const auto name=path.substr(slash+1);
    if(name.empty() || name=="." || name=="..")return -1;
    Fd parent(::open((slash==0?"/":path.substr(0,slash)).c_str(),O_RDONLY|O_DIRECTORY|O_CLOEXEC));
    if(parent.value<0)return -1;
    if(::mkdirat(parent.value,name.c_str(),0700)<0 && errno!=EEXIST)return -1;
    Fd directory(::openat(parent.value,name.c_str(),O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC));
    struct stat st{};
    if(directory.value<0 || ::fstat(directory.value,&st)<0 || st.st_uid!=::geteuid() ||
        (st.st_mode&0777)!=0700 || ::fsync(parent.value)<0)return -1;
    const auto fd=directory.value;directory.value=-1;return fd;
}
std::string hex(const unsigned char* bytes,unsigned count) {
    constexpr char digits[]="0123456789abcdef";std::string result;result.reserve(count*2);
    for(unsigned i=0;i<count;++i) { result+=digits[bytes[i]>>4];result+=digits[bytes[i]&15]; }
    return result;
}
using Record=std::array<unsigned char,52>;
constexpr unsigned char Magic[8]={'D','M','R','M','I','0','1','\n'};
constexpr unsigned char Marker[8]={'M','I','L','O','C','K','1','\n'};
bool authenticate(const Key& key,const Record& record,unsigned char* digest) noexcept {
    unsigned length=0;
    return HMAC(EVP_sha256(),key.data(),key.size(),record.data(),20,digest,&length)!=nullptr && length==32;
}
bool encode(const Key& key,std::uint32_t seed,std::uint64_t used,Record& record) noexcept {
    std::copy_n(Magic,8,record.begin());
    for(unsigned n=0;n<4;++n)record[8+n]=seed>>(24-8*n);
    for(unsigned n=0;n<8;++n)record[12+n]=used>>(56-8*n);
    return authenticate(key,record,record.data()+20);
}
bool decode(const Key& key,const Record& record,std::uint32_t& seed,std::uint64_t& used) noexcept {
    unsigned char mac[32]{};
    if(std::memcmp(record.data(),Magic,8) || !authenticate(key,record,mac) || CRYPTO_memcmp(mac,record.data()+20,32))return false;
    seed=0;used=0;
    for(unsigned n=0;n<4;++n)seed=(seed<<8)|record[8+n];
    for(unsigned n=0;n<8;++n)used=(used<<8)|record[12+n];
    return seed!=0 && used<=MiPeriod;
}
struct TempFile {
    int directory;std::string name;bool renamed=false,created=false;
    ~TempFile(){if(created && !renamed)::unlinkat(directory,name.c_str(),0);}
};
bool reserve(const std::string& directory,const Key& key,std::uint32_t capacity,MiReservation& result) {
    if(!capacity || capacity>MaxSuperframes)return false;
    Fd dir(openDirectory(directory));if(dir.value<0)return false;
    unsigned char fingerprint[32]{};unsigned length=0;
    if(EVP_Digest(key.data(),key.size(),fingerprint,&length,EVP_sha256(),nullptr)!=1 || length!=32)return false;
    const auto prefix=hex(fingerprint,32),lockName=prefix+".lock",stateName=prefix+".state";
    Fd lock(::openat(dir.value,lockName.c_str(),O_RDWR|O_CREAT|O_NOFOLLOW|O_CLOEXEC,0600));
    if(lock.value<0 || !privateFile(lock.value,0600))return false;
    while(::flock(lock.value,LOCK_EX)<0)if(errno!=EINTR)return false;
    struct stat lockStat{};if(::fstat(lock.value,&lockStat)<0)return false;
    bool established=false;
    if(lockStat.st_size==8) {
        unsigned char marker[8]{};
        if(!readBytes(lock.value,marker,8) || std::memcmp(marker,Marker,8))return false;
        established=true;
    } else if(lockStat.st_size!=0)return false;
    std::uint32_t seed=0;std::uint64_t used=0;
    Fd current(::openat(dir.value,stateName.c_str(),O_RDONLY|O_NOFOLLOW|O_CLOEXEC));
    if(current.value>=0) {
        Record record{};
        if(!privateFile(current.value,0600,record.size()) || !readBytes(current.value,record.data(),record.size()) || !decode(key,record,seed,used))return false;
    } else {
        if(errno!=ENOENT || established)return false;
        for(unsigned tries=0;tries<8 && !seed;++tries)if(RAND_bytes(reinterpret_cast<unsigned char*>(&seed),sizeof(seed))!=1)return false;
        if(!seed)return false;
    }
    if(used+capacity>MiPeriod)return false;
    const auto mi=advanceMi(seed,used);if(!mi)return false;
    Record record{};if(!encode(key,seed,used+capacity,record))return false;
    unsigned char nonce[16]{};if(RAND_bytes(nonce,sizeof(nonce))!=1)return false;
    TempFile temp{dir.value,prefix+".tmp."+hex(nonce,sizeof(nonce))};
    Fd file(::openat(dir.value,temp.name.c_str(),O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600));
    temp.created=file.value>=0;
    if(file.value<0 || !privateFile(file.value,0600) || !writeBytes(file.value,record.data(),record.size()) || ::fsync(file.value)<0)return false;
    const auto closed=::close(file.value);file.value=-1;if(closed<0)return false;
    if(::renameat(dir.value,temp.name.c_str(),dir.value,stateName.c_str())<0)return false;
    temp.renamed=true;
    if(::fsync(dir.value)<0)return false;
    if(!established && !writeBytes(lock.value,Marker,sizeof(Marker)))return false;
    if(::fsync(lock.value)<0 || ::fsync(dir.value)<0)return false;
    result={mi,capacity,used};return true;
}
}
std::uint32_t advanceMi(std::uint32_t word,std::uint64_t count) noexcept {
    Matrix map{};for(unsigned i=0;i<32;++i)map[i]=step(1u<<i);
    while(count) {
        if(count&1)word=applyMatrix(map,word);
        Matrix square{};for(unsigned i=0;i<32;++i)square[i]=applyMatrix(map,map[i]);
        map=square;count>>=1;
    }
    return word;
}
bool reserveMi(const std::string& directory,const Key& key,std::uint32_t capacity,MiReservation& output) noexcept {
    output={};
    try { return reserve(directory,key,capacity,output); }
    catch(...) { output={};return false; }
}
bool burstPosition(const MiReservation& r,std::uint32_t sf,std::uint8_t burst,Position& output) noexcept {
    output={};
    if(!r.mi || !r.superframes || r.superframes>MaxSuperframes || sf>=r.superframes || burst>=6 || r.offset>=MiPeriod || r.offset+r.superframes>MiPeriod)return false;
    output={r.mi,sf,burst};return true;
}
}
