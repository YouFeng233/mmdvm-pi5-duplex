/* SPDX-License-Identifier: GPL-2.0-or-later
 * Two connected Unix datagram pairs, one endpoint per process.
 * SIP media callbacks only move 20 ms of mono S16 audio at a time. */
#include <pjmedia/port.h>
#include <sys/socket.h>
#include <stdatomic.h>
#include <string.h>
#include <unistd.h>
static int ctl=-1, audio=-1;
static atomic_int connected;
static pjmedia_port port;
static void event(const char *s) {
    if(send(ctl,s,strlen(s),MSG_DONTWAIT|MSG_NOSIGNAL)<0) _exit(3);
}
static void flush_input(void) {
    char buf[320];
    while(recv(audio,buf,sizeof(buf),MSG_DONTWAIT)>0) {}
}
static pj_status_t tx(pjmedia_port *unused,pjmedia_frame *f) {
    if(f->size < 320) return PJ_EINVAL;
    if(!atomic_load(&connected) || recv(audio,f->buf,320,MSG_DONTWAIT)!=320)
        memset(f->buf,0,320);
    f->type=PJMEDIA_FRAME_TYPE_AUDIO;
    f->size=320;
    return PJ_SUCCESS;
}
static pj_status_t rx(pjmedia_port *unused,pjmedia_frame *f) {
    if(atomic_load(&connected) && f->type==PJMEDIA_FRAME_TYPE_AUDIO && f->size==320)
        (void)send(audio,f->buf,320,MSG_DONTWAIT|MSG_NOSIGNAL);
    return PJ_SUCCESS;
}
