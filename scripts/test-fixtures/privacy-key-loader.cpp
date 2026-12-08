// Test-only CLI: exercise the actual QueueCipher key-loading API without UART.
#include "QueueCipher.hpp"
#include <cstdio>
#include <cstring>
int main(int argc,char** argv) {
 if(argc<3 || argc%2!=1)return 2;
 dmr::privacy::QueueCipher queue;
 for(int i=1;i<argc;i+=2) {
  if(std::strcmp(argv[i],"0") && std::strcmp(argv[i],"1"))return 2;
  queue.configure(!std::strcmp(argv[i],"1"),argv[i+1],"/unused-test-state",1,180);
  std::printf("%d %d\n",int(queue.enabled()),int(queue.available()));
 }
 return 0;
}
