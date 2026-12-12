/* SPDX-License-Identifier: GPL-2.0-or-later
 * Local test endpoint, PJSIP 2.18. No real accounts, sound device or PSTN.
 * One process per user agent. Two private datagram socketpairs for control
 * and S16LE media. Never accept a URI, telephone number or address over IPC.
 */
#include <pjsua-lib/pjsua.h>
#include <pjmedia/port.h>
#include <sys/socket.h>
#include <net/if.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <stdatomic.h>
#include <errno.h>
static int ctl, audio;
static pjsua_call_id active = PJSUA_INVALID_ID;
static pjsua_acc_id account;
static pjsua_conf_port_id bus;
static atomic_int connected;
static pjmedia_port port;
static char destination[96], expected[24];
#define OK(call) do { pj_status_t rc=(call); if(rc!=PJ_SUCCESS){ \
    fprintf(stderr, "PJSIP line %d: %d\n",__LINE__,rc); exit(2); } } while(0)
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
static void on_state(pjsua_call_id id, pjsip_event *ev) {
    pjsua_call_info info;
    if(id!=active || pjsua_call_get_info(id,&info)!=PJ_SUCCESS) return;
    if(info.state==PJSIP_INV_STATE_DISCONNECTED){
        atomic_store(&connected,0);
        active=PJSUA_INVALID_ID;
        flush_input();
        event("ended");
    } else if(info.state==PJSIP_INV_STATE_CONFIRMED){
        flush_input();
        atomic_store(&connected,1);
        event("connected");
    } else if(info.state==PJSIP_INV_STATE_EARLY && info.role==PJSIP_ROLE_UAC)
        event("ringing");
}
static void on_media(pjsua_call_id id) {
    pjsua_call_info info;
    if(id!=active || pjsua_call_get_info(id,&info)!=PJ_SUCCESS ||
       info.media_status!=PJSUA_CALL_MEDIA_ACTIVE) return;
    pjsua_conf_port_id remote=pjsua_call_get_conf_port(id);
    OK(pjsua_conf_connect(remote,bus));
    OK(pjsua_conf_connect(bus,remote));
    event("media");
}
static void incoming(pjsua_acc_id aid,pjsua_call_id id,pjsip_rx_data *msg) {
    pjsip_uri *uri=pjsip_uri_get_uri(msg->msg_info.from->uri);
    if(active!=PJSUA_INVALID_ID || !PJSIP_URI_SCHEME_IS_SIP(uri) ||
       pj_strcmp2(&((pjsip_sip_uri *)uri)->user,expected)!=0) {
        pjsua_call_answer(id,486,NULL,NULL);
        return;
    }
    active=id;
    OK(pjsua_call_answer(id,180,NULL,NULL));
    event("incoming");
}
static void digit(pjsua_call_id id, int value) {
    if (id==active && atomic_load(&connected) && value>='0' && value<='9') {
        char msg[]="digit:0";
        msg[6]=(char)value;
        event(msg);
    }
}
static void reg_state(pjsua_acc_id id){
    pjsua_acc_info ai;
    if(pjsua_acc_get_info(id,&ai)==PJ_SUCCESS && ai.status==200 && ai.expires>0)
        event("registered");
}
static unsigned number(const char *value){
    char *end=NULL;
    long n=strtol(value,&end,10);
    if(!*value || *end || n<1 || n>65535) exit(1);
    return (unsigned)n;
}
int main(int argc,char **argv) {
    if(argc!=7) return 1;
    struct if_nameindex *ifs=if_nameindex();
    if(!ifs || !ifs[0].if_name || strcmp(ifs[0].if_name,"lo") || ifs[1].if_name) return 1;
    if_freenameindex(ifs);
    ctl=number(argv[1]); audio=number(argv[2]);
    unsigned local=number(argv[3]), peer=number(argv[4]), registrar=number(argv[5]);
    const int radio=!strcmp(argv[6],"radio");
    const char *user=radio ? "radio" : "mobile";
    strcpy(expected,radio ? "mobile" : "radio");
    char identity[96], registration[96];
    snprintf(identity,sizeof(identity),"sip:%s@127.0.0.1:%u",user,local);
    snprintf(destination,sizeof(destination),"sip:%s@127.0.0.1:%u",expected,peer);
    snprintf(registration,sizeof(registration),"sip:127.0.0.1:%u",registrar);
    OK(pjsua_create());
    pjsua_config cfg;
    pjsua_config_default(&cfg);
    cfg.thread_cnt=0;
    cfg.max_calls=2;
    cfg.cb.on_incoming_call=incoming;
    cfg.cb.on_call_state=on_state;
    cfg.cb.on_call_media_state=on_media;
    cfg.cb.on_reg_state=reg_state;
    cfg.cb.on_dtmf_digit=digit;
    pjsua_logging_config log;
    pjsua_logging_config_default(&log);
    log.level=1; log.console_level=1; log.msg_logging=PJ_FALSE;
    pjsua_media_config media;
    pjsua_media_config_default(&media);
    media.clock_rate=8000; media.snd_clock_rate=8000;
    media.channel_count=1; media.audio_frame_ptime=20;
    media.no_vad=PJ_TRUE; media.ec_tail_len=0; media.snd_auto_close_time=-1;
    OK(pjsua_init(&cfg,&log,&media));
    pjsua_transport_config tc;
    pjsua_transport_config_default(&tc);
    tc.port=local;
    tc.bound_addr=tc.public_addr=pj_str("127.0.0.1");
    OK(pjsua_transport_create(PJSIP_TRANSPORT_UDP,&tc,NULL));
    OK(pjsua_start());
    OK(pjsua_set_null_snd_dev());
    pj_str_t name=pj_str("local-pcm");
    OK(pjmedia_port_info_init(&port.info,&name,PJMEDIA_SIG_CLASS_PORT_AUD('L','B'),8000,1,16,160));
    port.get_frame=tx; port.put_frame=rx;
    pj_pool_t *pool=pjsua_pool_create("media",4096,4096);
    OK(pjsua_conf_add_port(pool,&port,&bus));
    pjsua_codec_info codecs[64]; unsigned count=64;
    OK(pjsua_enum_codecs(codecs,&count));
    for(unsigned i=0;i<count;i++) {
        pj_str_t *id=&codecs[i].codec_id;
        int g711=(pj_stricmp2(id,"PCMA/8000/1")==0 || pj_stricmp2(id,"PCMU/8000/1")==0);
        OK(pjsua_codec_set_priority(id,g711?240:0));
    }
    pjsua_acc_config ac;
    pjsua_acc_config_default(&ac);
    ac.id=pj_str(identity);
    ac.reg_uri=pj_str(registration);
    ac.allow_contact_rewrite=PJ_FALSE;
    ac.rtp_cfg.port=radio?28000:29000;
    ac.rtp_cfg.bound_addr=ac.rtp_cfg.public_addr=pj_str("127.0.0.1");
    ac.cred_count=1;
    ac.cred_info[0].realm=pj_str("local.invalid");
    ac.cred_info[0].scheme=pj_str("digest");
    ac.cred_info[0].username=pj_str((char*)user);
    ac.cred_info[0].data_type=PJSIP_CRED_DATA_PLAIN_PASSWD;
    ac.cred_info[0].data=pj_str("isolated-test-fixture");
    OK(pjsua_acc_add(&ac,PJ_TRUE,&account));
    event("ready");
    for(;;) {
        pjsua_handle_events(5);
        char cmd[16];
        ssize_t n=recv(ctl,cmd,sizeof(cmd),MSG_DONTWAIT);
        if(n<0 && (errno==EWOULDBLOCK || errno==EINTR)) continue;
        if(n<=0 || cmd[0]=='Q') break;
        if(n!=1) continue;
        if(!radio && cmd[0]>='0' && cmd[0]<='9' && active!=PJSUA_INVALID_ID && atomic_load(&connected)){
            pj_str_t dtmf={cmd,1};
            OK(pjsua_call_dial_dtmf(active,&dtmf));
        } else if(cmd[0]=='D' && active==PJSUA_INVALID_ID) {
            pj_str_t dst=pj_str(destination);
            pj_status_t rc=pjsua_call_make_call(account,&dst,NULL,NULL,NULL,&active);
            if(rc!=PJ_SUCCESS){active=PJSUA_INVALID_ID;event("failed");}
        } else if(cmd[0]=='A' && active!=PJSUA_INVALID_ID && !atomic_load(&connected)){
            if(pjsua_call_answer(active,200,NULL,NULL)!=PJ_SUCCESS) event("failed");
        } else if(cmd[0]=='H' && active!=PJSUA_INVALID_ID) {
            atomic_store(&connected,0);
            pjsua_call_hangup(active,0,NULL,NULL);
        }
    }
    atomic_store(&connected,0);
    return pjsua_destroy2(PJSUA_DESTROY_NO_NETWORK)!=PJ_SUCCESS;
}
