#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
/* Disposable-VM fault injection only. Never installed into production images. */
static void after_replace(const char* destination,int result) {
 if(result==0 && strcmp(destination,"/etc/mmdvm-dmr/RFPrivacy.key")==0 &&
    access("/etc/mmdvm-dmr/.RFPrivacy.pending",F_OK)==0 &&
    access("/run/dmr-control/privacy-test-pause",F_OK)==0) {
  int fd=open("/run/dmr-control/privacy-test-paused",O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC,0600);
  if(fd>=0){const char message[]="key renamed before transaction commit\n";write(fd,message,sizeof(message)-1);fsync(fd);close(fd);}
  for(;;)pause();
 }
}
int rename(const char* source,const char* destination) {
 int (*original)(const char*,const char*)=dlsym(RTLD_NEXT,"rename");
 int result=original(source,destination);after_replace(destination,result);return result;
}
int renameat(int oldfd,const char* source,int newfd,const char* destination) {
 int (*original)(int,const char*,int,const char*)=dlsym(RTLD_NEXT,"renameat");
 int result=original(oldfd,source,newfd,destination);after_replace(destination,result);return result;
}
