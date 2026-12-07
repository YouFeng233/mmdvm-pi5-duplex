#include "MiAllocator.hpp"
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>
#include <atomic>
using namespace dmr::privacy;
int main(int argc,char** argv) {
    if(argc==4 && std::string(argv[1])=="advance") {
        std::printf("%u\n",advanceMi(std::stoul(argv[2]),std::stoull(argv[3])));return 0;
    }
    if(argc==4 && std::string(argv[1])=="threads") {
        Key key{};for(unsigned i=0;i<32;++i)key[i]=i;
        std::array<MiReservation,24> results{};std::array<bool,24> ok{};
        std::atomic<bool> go{false};std::vector<std::thread> threads;
        const auto capacity=std::stoul(argv[3]);
        for(unsigned i=0;i<24;++i)threads.emplace_back([&,i]{
            while(!go.load())std::this_thread::yield();
            ok[i]=reserveMi(argv[2],key,capacity,results[i]);
        });
        go=true;for(auto& t:threads)t.join();std::printf("[");
        for(unsigned i=0;i<24;++i)std::printf("%s{\"ok\":%s,\"mi\":%u,\"offset\":%llu}",
            i?",":"",ok[i]?"true":"false",results[i].mi,static_cast<unsigned long long>(results[i].offset));
        std::puts("]");return 0;
    }
    if((argc!=4 && argc!=5) || std::string(argv[3])!="reserve")return 2;
    Key key{};for(unsigned i=0;i<32;++i)key[i]=i;
    if(argc==5)key[0]^=std::stoul(argv[4]);
    MiReservation r{999,999,999};
    const auto ok=reserveMi(argv[1],key,std::stoul(argv[2]),r);
    Position p{};const auto allowed=ok && burstPosition(r,r.superframes-1,5,p);
    const auto past=ok && burstPosition(r,r.superframes,0,p);
    std::printf("{\"ok\":%s,\"mi\":%u,\"capacity\":%u,\"offset\":%llu,\"last_position_allowed\":%s,\"past_end_allowed\":%s}\n",
        ok?"true":"false",r.mi,r.superframes,static_cast<unsigned long long>(r.offset),allowed?"true":"false",past?"true":"false");
    return 0;
}
