#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
/* Test-only syscall fault injection, loaded solely into isolated CLI workers. */
static int sync_count;
int fsync(int fd) {
    int (*original)(int)=dlsym(RTLD_NEXT,"fsync");
    const char* fail=getenv("DMR_MI_TEST_FAIL_SYNC"),*crash=getenv("DMR_MI_TEST_CRASH_SYNC");
    ++sync_count;
    if(fail && sync_count==atoi(fail)){errno=EIO;return -1;}
    int result=original(fd);
    if(crash && sync_count==atoi(crash))_exit(86);
    return result;
}
int renameat(int a,const char* b,int c,const char* d) {
    int (*original)(int,const char*,int,const char*)=dlsym(RTLD_NEXT,"renameat");
    int result=original(a,b,c,d);
    if(getenv("DMR_MI_TEST_CRASH_RENAME"))_exit(86);
    return result;
}
ssize_t write(int fd,const void* data,size_t n) {
    ssize_t (*original)(int,const void*,size_t)=dlsym(RTLD_NEXT,"write");
    struct stat st;
    if(getenv("DMR_MI_TEST_FAIL_WRITE") && fstat(fd,&st)==0 && S_ISREG(st.st_mode)){errno=ENOSPC;return -1;}
    return original(fd,data,n);
}
int RAND_bytes(unsigned char* data,int n) {
    int (*original)(unsigned char*,int)=dlsym(RTLD_NEXT,"RAND_bytes");
    if(getenv("DMR_MI_TEST_FAIL_RANDOM"))return 0;
    if(getenv("DMR_MI_TEST_ZERO_RANDOM")){memset(data,0,n);return 1;}
    return original(data,n);
}
