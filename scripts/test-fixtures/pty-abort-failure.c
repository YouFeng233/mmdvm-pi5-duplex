#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
/* Test-only: fail exactly one whole PTY abort write after an armed skip count.
 * The binary marker is slot, skip, kind (1=EIO), reserved, nonce[8].
 * No marker or production/non-PTY descriptors always call the real write. */
ssize_t write(int fd, const void *buffer, size_t length) {
 ssize_t (*original)(int,const void*,size_t)=dlsym(RTLD_NEXT,"write");
 if (!original) { errno=ENOSYS; return -1; }
 const unsigned char *data=buffer;
 const char *marker=getenv("DMR_TEST_ABORT_FAILURE");
 if (!marker || length!=4 || data[0]!=0xe0 || data[1]!=4 || data[2]!=0x1e)
  return original(fd,buffer,length);
 char link[64],target[256];snprintf(link,sizeof(link),"/proc/self/fd/%d",fd);
 ssize_t n=readlink(link,target,sizeof(target)-1);
 if(n<=0)return original(fd,buffer,length);
 target[n]=0;if(strncmp(target,"/dev/pts/",9))return original(fd,buffer,length);
 int input=open(marker,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
 if(input<0)return original(fd,buffer,length);
 struct stat info;unsigned char armed[12];
 int valid=fstat(input,&info)==0 && S_ISREG(info.st_mode) && info.st_size==12 && read(input,armed,12)==12;
 close(input);
 if(!valid || armed[0]!=data[3] || armed[2]!=1)return original(fd,buffer,length);
 static unsigned char previous[12];static unsigned skip;static int seen;
 if(!seen || memcmp(previous,armed,12)) {memcpy(previous,armed,12);skip=armed[1];seen=1;}
 if(skip) {--skip;return original(fd,buffer,length);}
 if(unlink(marker))return original(fd,buffer,length);
 char event_path[4096],event[128];
 int count=snprintf(event_path,sizeof(event_path),"%s.events",marker);
 if(count>0 && (size_t)count<sizeof(event_path)) {
  int output=open(event_path,O_WRONLY|O_APPEND|O_CREAT|O_NOFOLLOW|O_CLOEXEC,0600);
  if(output>=0) {
   count=snprintf(event,sizeof(event),"{\"slot\":%u,\"error\":\"EIO\",\"bytes_written\":0}\n",data[3]);
   if(count>0 && (size_t)count<sizeof(event))original(output,event,(size_t)count);
   close(output);
  }
 }
 errno=EIO;return -1;
}
