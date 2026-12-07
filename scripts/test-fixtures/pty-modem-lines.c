#define _GNU_SOURCE
#include <sys/ioctl.h>
#include <dlfcn.h>
#include <stdarg.h>
#include <unistd.h>
#include <stdio.h>
#include <string.h>
/* Test-only PTY fixture: PTYs do not have physical DTR/RTS modem lines. */
int ioctl(int fd, unsigned long request, ...) {
 va_list args; va_start(args,request); void *value=va_arg(args,void*); va_end(args);
 char path[64],target[256];snprintf(path,sizeof(path),"/proc/self/fd/%d",fd);
 ssize_t count=readlink(path,target,sizeof(target)-1);
 if(count>0){target[count]=0;if(strncmp(target,"/dev/pts/",9)==0){
  if(request==TIOCMGET){*(int*)value=0;return 0;}
  if(request==TIOCMSET || request==TIOCMBIS || request==TIOCMBIC)return 0;
 }}
 int (*original)(int,unsigned long,...)=dlsym(RTLD_NEXT,"ioctl");
 return original(fd,request,value);
}
