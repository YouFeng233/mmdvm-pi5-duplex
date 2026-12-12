/* SPDX-License-Identifier: GPL-2.0-or-later
 * Standby is receive-only. Profile duplex requires a separate explicit entry point.
 * No log callback, account info or server strings in status output.
 */
#include <pjsua-lib/pjsua.h>
#include <pjmedia/tonegen.h>
#include <time.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "pcm.h"
#include <errno.h>
static int stream, standby, armed, online, preset_mode;
static char target_domain[255] = "127.0.0.1:15062";
static pjsua_acc_id line_id;
static char book[16][11];
static unsigned entries;
static time_t valid_until;
static int status, registered, released, stopping;
static void reg(pjsua_acc_id id,pjsua_reg_info *info) {
    const struct pjsip_regc_cbparam *cb=info->cbparam;
    if (!cb) return;
    status=cb->code;
    if (cb->status==PJ_SUCCESS && status/100==2 && cb->rdata) {
        if (stopping && cb->is_unreg) released=1;
        if (!stopping && !cb->is_unreg && cb->expiration>0) {
            if (standby && registered) event(online?"renewed":"online");
            registered=online=1;
            valid_until=time(NULL)+(cb->expiration>86400?86400:cb->expiration);
        }
    }
}
static int ivr, fixture, calls, prompted, ready, first;
static volatile sig_atomic_t finish;
static pjsua_call_id current=PJSUA_INVALID_ID;
static time_t started, next_prompt;
static pjmedia_port *tones;
static pjsua_conf_port_id bus;
static pj_sockaddr proxy;
static atomic_int pending, accepted;

static void stop(int signum) { finish=1; }

static void play(int count, int hz) {
    pjmedia_tone_desc d[3]={0};
    if (count<1 || count>3) return;
    for (int i=0;i<count;i++) {
        d[i].freq1=hz;
        d[i].on_msec=220;
        d[i].off_msec=190;
        d[i].volume=7600;
    }
    pjmedia_tonegen_stop(tones);
    pjmedia_tonegen_play(tones,count,d,0);
}

static void incoming(pjsua_acc_id a,pjsua_call_id c,pjsip_rx_data *msg) {
    if ((preset_mode && !standby) || !ivr || !registered || stopping || finish || current!=PJSUA_INVALID_ID ||
        (standby?(!online || !armed):calls>=6)) {
        pjsua_call_answer(c,480,NULL,NULL);
        return;
    }
    if (pj_sockaddr_cmp(&msg->pkt_info.src_addr,&proxy)!=0) {
        puts("event=source-rejected");
        pjsua_call_answer(c,403,NULL,NULL);
        return;
    }
    if (standby) armed=0;
    else ++calls;
    current=c;
    first=ready=prompted=0;
    atomic_store(&pending,0);
    started=time(NULL);
    if (stream) {
        if (pjsua_call_answer(c,180,NULL,NULL)!=PJ_SUCCESS) {
            pjsua_call_hangup(c,0,NULL,NULL);
            return;
        }
        event("incoming");
        return;
    }
    puts("event=incoming");
    if (pjsua_call_answer(c,200,NULL,NULL)!=PJ_SUCCESS) {
        pjsua_call_hangup(c,0,NULL,NULL);
        current=PJSUA_INVALID_ID;
        puts("event=answer-failed");
    }
}

static void state(pjsua_call_id id,pjsip_event *ev) {
    pjsua_call_info info;
    if (current!=id || pjsua_call_get_info(id,&info)!=PJ_SUCCESS) return;
    if (info.state==PJSIP_INV_STATE_DISCONNECTED) {
        atomic_store(&accepted,0);
        current=PJSUA_INVALID_ID;
        if (stream) {
            atomic_store(&connected,0);
            flush_input();
            event("ended");
        } else {
            pjmedia_tonegen_stop(tones);
            puts("event=ended");
        }
    } else if (info.state==PJSIP_INV_STATE_CONFIRMED) {
        atomic_store(&accepted,id+1);
        if (stream) {
            flush_input();
            atomic_store(&connected,1);
            event("connected");
        } else puts("event=connected");
    }
}

static void media_state(pjsua_call_id id) {
    pjsua_call_info info;
    if (current!=id || pjsua_call_get_info(id,&info)!=PJ_SUCCESS) return;
    ready=(info.media_status==PJSUA_CALL_MEDIA_ACTIVE &&
           pjsua_conf_connect(bus,pjsua_call_get_conf_port(id))==PJ_SUCCESS);
    if (stream && ready) {
        ready=pjsua_conf_connect(pjsua_call_get_conf_port(id),bus)==PJ_SUCCESS;
        event(ready?"media":"failed");
    }
}

/* No phone-number collection. Accept only the fixed local menu, discard all
 * other inputs. The PJSIP RTP thread never controls a call or radio. */
static void keypress(pjsua_call_id id, int digit) {
    if (atomic_load(&accepted)==id+1) {
        if (stream) {
            if (digit>='0' && digit<='9') {
                char msg[]="digit:0";
                msg[6]=(char)digit;
                event(msg);
            }
            return;
        }
        int key=(digit>='0' && digit<='2') ? digit-'0'+1 : 4;
        atomic_store(&pending,key);
    }
}

static void menu(void) {
    if (current==PJSUA_INVALID_ID) return;
    time_t now=time(NULL);
    if (now-started>=45) {
        pjsua_call_hangup(current,0,NULL,NULL);
        return;
    }
    if (!ready || !atomic_load(&accepted)) return;
    if (!prompted || now>=next_prompt) {
        play(2,520);
        first=0;
        prompted=1;
        next_prompt=now+12;
        puts("event=prompt");
    }
    int key=atomic_exchange(&pending,0);
    if (!key) return;
    if (!first && key==3) {
        first=1;
        next_prompt=now+6;
        return;
    }
    if (first && key<=3) {
        const char *route[]={"group","first","second"};
        printf("route=%s\n",route[key-1]);
        play(key==1?3:key-1,920);
    } else {
        play(1,290);
        puts("event=invalid");
    }
    first=0;
    next_prompt=now+12;
}

static int local_pair(const char *s) {
    char *end;
    long n=strtol(s,&end,10);
    if (!*s || *end || n<3 || n>65535) return -1;
    int type;
    socklen_t len=sizeof(type);
    struct sockaddr_storage ss;
    if (getsockopt(n,SOL_SOCKET,SO_TYPE,&type,&len) || type!=SOCK_DGRAM) return -1;
    len=sizeof(ss);
    if (getpeername(n,(struct sockaddr *)&ss,&len) || ss.ss_family!=AF_UNIX) return -1;
    return (int)n;
}

static void handle_command(void) {
    char cmd[8];
    ssize_t n=recv(ctl,cmd,sizeof(cmd),MSG_DONTWAIT);
    if (n<0 && (errno==EWOULDBLOCK || errno==EINTR)) return;
    if (preset_mode && n==2 && cmd[0]=='P') {
        unsigned index=(unsigned char)cmd[1];
        if (index>=entries || !online || stopping || (standby && !armed) || current!=PJSUA_INVALID_ID) {
            event("blocked");
            return;
        }
        if (standby) armed=0;
        char uri[288];
        snprintf(uri,sizeof(uri),"sip:%s@%s",book[index],target_domain);
        pj_str_t dst=pj_str(uri);
        started=time(NULL);
        if (pjsua_call_make_call(line_id,&dst,NULL,NULL,NULL,&current)!=PJ_SUCCESS) {
            current=PJSUA_INVALID_ID;
            event("failed");
        }
        return;
    }
    if (n!=1 || cmd[0]=='Q') {finish=1; return;}
    if (standby && cmd[0]=='X') {armed=0; return;}
    if (standby && cmd[0]=='E' && current==PJSUA_INVALID_ID && online) {
        armed=1;
        event("armed");
        return;
    }
    if (current==PJSUA_INVALID_ID) return;
    if (cmd[0]=='A' && !atomic_load(&accepted)) {
        if (pjsua_call_answer(current,200,NULL,NULL)!=PJ_SUCCESS) {
            event("failed");
            pjsua_call_hangup(current,0,NULL,NULL);
        }
    } else if (cmd[0]=='H') {
        atomic_store(&connected,0);
        pjsua_call_hangup(current,0,NULL,NULL);
    }
}

/* An established peer may not request a new outgoing target via REFER. */
static void reject_transfer(pjsua_call_id id, const pj_str_t *dst, pjsip_status_code *code) {
    *code=PJSIP_SC_FORBIDDEN;
}

/* A redirect must never turn a preset into a call to a different destination. */
static pjsip_redirect_op reject_redirect(pjsua_call_id id, const pjsip_uri *target,
                                         const pjsip_event *event_data) {
    return PJSIP_REDIRECT_STOP;
}

static void discard(int level,const char *text,int len) {}
static int read_value(char *s, size_t size) {
    if (!fgets(s, size, stdin)) return 0;
    size_t n=strcspn(s,"\r\n");
    if (!n || s[n]!='\n') return 0;
    s[n]=0;
    for (size_t i=0; i<n; ++i)
        if ((unsigned char)s[i]<' ' || (unsigned char)s[i]>126) return 0;
    return 1;
}
#define TRY(x) do { if ((x)!=PJ_SUCCESS) {fprintf(stderr,"failure at %d\n",__LINE__);return 2;} } while (0)
int main(int argc,char **argv) {
    if (!geteuid() || argc<2) return 1;
    const int profile_duplex=!strcmp(argv[1],"--profile-duplex");
    const int test_duplex=!strcmp(argv[1],"--fixture-duplex");
    standby=profile_duplex || test_duplex || !strcmp(argv[1],"--standby") || !strcmp(argv[1],"--fixture-standby");
    const int test_book=test_duplex || !strcmp(argv[1],"--fixture-presets");
    preset_mode=profile_duplex || test_book;
    stream=preset_mode || standby || !strcmp(argv[1],"--fixture-media") || !strcmp(argv[1],"--receive-media");
    if (argc!=(stream?4:2)) return 1;
    if (stream) {
        ctl=local_pair(argv[2]);
        audio=local_pair(argv[3]);
        if (ctl<0 || audio<0 || ctl==audio) return 1;
    }
    fixture=test_book || !strcmp(argv[1],"--fixture") || !strcmp(argv[1],"--fixture-ivr")
             || !strcmp(argv[1],"--fixture-media") || !strcmp(argv[1],"--fixture-standby");
    ivr=stream || !strcmp(argv[1],"--receive-test") || !strcmp(argv[1],"--fixture-ivr");
    if (!fixture && !ivr && strcmp(argv[1],"--register-once")) return 1;
    setvbuf(stdout,NULL,_IOLBF,0);
    signal(SIGINT,stop);
    signal(SIGTERM,stop);
    char user[64]={}, pass[256]={}, identity[384], registrar[384];
    char server[255], auth[128], port_text[8], proto[8], realm[255];
    unsigned long remote_port=5060;
    int tcp=0;
    const char *login=user;
    if (!read_value(user,sizeof(user)) || !read_value(pass,sizeof(pass))) return 1;
    const char *domain="AussieBB.nms1.voice.wide.net.au";
    if (fixture) {
        if (strcmp(user,"radio") || strcmp(pass,"isolated-test-fixture")) return 1;
        domain="127.0.0.1:15068";
    } else if (standby && !strcmp(user,"profile-v1")) {
        // The credential contains only bounded fields, never a free-form SIP URI.
        const char *hostchars="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-";
        const char *userchars="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._+-";
        if (!read_value(server,sizeof(server)) || !read_value(port_text,sizeof(port_text)) ||
            !read_value(proto,sizeof(proto)) || !read_value(user,sizeof(user)) ||
            !read_value(auth,sizeof(auth)) || !read_value(realm,sizeof(realm)) ||
            (!profile_duplex && fgetc(stdin)!=EOF) || strspn(server,hostchars)!=strlen(server) ||
            strspn(realm,hostchars)!=strlen(realm) || strspn(port_text,"0123456789")!=strlen(port_text) ||
            strspn(user,userchars)!=strlen(user) ||
            strspn(auth,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._+-@")!=strlen(auth) ||
            (strcmp(proto,"udp") && strcmp(proto,"tcp"))) return 1;
        remote_port=strtoul(port_text,NULL,10);
        if (!remote_port || remote_port>65535) return 1;
        tcp=!strcmp(proto,"tcp");
        domain=server;
        login=auth;
        if (profile_duplex) strcpy(target_domain,realm);
    } else if (profile_duplex || strspn(user,"0123456789")!=strlen(user)) return 1;
    if (preset_mode) {
        char item[32];
        for (;;) {
            int first_byte=fgetc(stdin);
            if (first_byte==EOF) break;
            if (ungetc(first_byte,stdin)==EOF || !read_value(item,sizeof(item)) ||
                entries>=16 || strlen(item)!=10 || strncmp(item,"04",2) ||
                strspn(item,"0123456789")!=10) return 1;
            for (unsigned i=0;i<entries;i++)
                if (!strcmp(item,book[i])) return 1;
            memcpy(book[entries++],item,11);
        }
        if (ferror(stdin) || !entries) return 1;
    }
    snprintf(identity,sizeof(identity),"sip:%s@%s",user,login==auth?realm:domain);
    if (login==auth)
        snprintf(registrar,sizeof(registrar),"sip:%s:%lu;transport=%s",domain,remote_port,proto);
    else
        snprintf(registrar,sizeof(registrar),"sip:%s",domain);
    pj_log_set_level(0);
    pj_log_set_log_func(discard);
    TRY(pjsua_create());
    pjsua_config cfg;
    pjsua_config_default(&cfg);
    cfg.thread_cnt=0;
    cfg.cb.on_reg_state2=reg;
    cfg.cb.on_incoming_call=incoming;
    cfg.cb.on_call_state=state;
    cfg.cb.on_call_media_state=media_state;
    cfg.cb.on_dtmf_digit=keypress;
    cfg.cb.on_call_redirected=reject_redirect;
    cfg.cb.on_call_transfer_request=reject_transfer;
    cfg.max_calls=1;
    pjsua_logging_config log;
    pjsua_logging_config_default(&log);
    log.console_level=log.level=0;
    log.msg_logging=PJ_FALSE;
    log.cb=discard;
    pjsua_media_config media;
    pjsua_media_config_default(&media);
    media.clock_rate=media.snd_clock_rate=8000;
    media.channel_count=1;
    media.audio_frame_ptime=20;
    media.no_vad=PJ_TRUE;
    media.ec_tail_len=0;
    TRY(pjsua_init(&cfg,&log,&media));
    pj_str_t host=pj_str(fixture?"127.0.0.1":(char*)domain);
    TRY(pj_sockaddr_init(pj_AF_INET(),&proxy,&host,fixture?15062:(pj_uint16_t)remote_port));
    pjsua_transport_config tc;
    pjsua_transport_config_default(&tc);
    tc.port=fixture?15066:5060;
    if (fixture) tc.bound_addr=tc.public_addr=pj_str("127.0.0.1");
    TRY(pjsua_transport_create(tcp?PJSIP_TRANSPORT_TCP:PJSIP_TRANSPORT_UDP,&tc,NULL));
    TRY(pjsua_start());
    if (ivr) {
        TRY(pjsua_set_null_snd_dev());
        pj_pool_t *pool=pjsua_pool_create("tone",4096,4096);
        if (stream) {
            pj_str_t name=pj_str("local-pcm");
            TRY(pjmedia_port_info_init(&port.info,&name,PJMEDIA_SIG_CLASS_PORT_AUD('L','B'),8000,1,16,160));
            port.get_frame=tx;
            port.put_frame=rx;
            TRY(pjsua_conf_add_port(pool,&port,&bus));
        } else {
            TRY(pjmedia_tonegen_create(pool,8000,1,160,16,0,&tones));
            TRY(pjsua_conf_add_port(pool,tones,&bus));
        }
        pjsua_codec_info codecs[64]; unsigned count=64;
        TRY(pjsua_enum_codecs(codecs,&count));
        for(unsigned i=0;i<count;i++) {
            pj_str_t *cid=&codecs[i].codec_id;
            int g711=!pj_stricmp2(cid,"PCMA/8000/1") || !pj_stricmp2(cid,"PCMU/8000/1");
            TRY(pjsua_codec_set_priority(cid,g711?240:0));
        }
    } else pjsua_set_no_snd_dev();
    pjsua_acc_config ac;
    pjsua_acc_config_default(&ac);
    ac.id=pj_str(identity);
    ac.reg_uri=pj_str(registrar);
    char route[400];
    if (profile_duplex) {
        /* Address the number at the identity domain, via the selected server.
         * REGISTER already targets the server directly. */
        snprintf(route,sizeof(route),"%s;lr",registrar);
        ac.proxy_cnt=1;
        ac.proxy[0]=pj_str(route);
        ac.reg_use_proxy=0;
    }
    ac.allow_contact_rewrite=fixture?PJ_FALSE:PJ_TRUE;
    ac.reg_timeout=300;
    ac.rtp_cfg.port=28200;
    if (fixture) ac.rtp_cfg.bound_addr=ac.rtp_cfg.public_addr=pj_str("127.0.0.1");
    ac.reg_retry_interval=standby?180:0;
    ac.reg_first_retry_interval=standby?60:0;
    ac.cred_count=1;
    ac.cred_info[0].realm=pj_str(fixture?"local.invalid":"*");
    ac.cred_info[0].scheme=pj_str("digest");
    ac.cred_info[0].username=pj_str((char*)login);
    ac.cred_info[0].data_type=PJSIP_CRED_DATA_PLAIN_PASSWD;
    ac.cred_info[0].data=pj_str(pass);
    TRY(pjsua_acc_add(&ac,PJ_TRUE,&line_id));
    explicit_bzero(pass,sizeof(pass));
    for(int i=0;i<650 && !registered && status<300;i++) pjsua_handle_events(20);
    printf("register=%d accepted=%d\n",status,registered);
    if (registered) {
        if (ivr) {
            if (stream) event("registered");
            time_t until=time(NULL)+(stream?300:(fixture?25:900));
            while (!finish && (standby || (time(NULL)<until && (calls<6 || current!=PJSUA_INVALID_ID)))) {
                if (standby && online && time(NULL)>=valid_until) {
                    online=armed=0;
                    event("offline");
                }
                pjsua_handle_events(10);
                if (stream) {
                    handle_command();
                    if (current!=PJSUA_INVALID_ID && time(NULL)-started>=60)
                        pjsua_call_hangup(current,0,NULL,NULL);
                } else menu();
            }
        }
        stopping=1;
        if (current!=PJSUA_INVALID_ID) {
            pjsua_call_hangup(current,0,NULL,NULL);
            for (int n=0;n<60 && current!=PJSUA_INVALID_ID;n++) pjsua_handle_events(20);
        }
        status=0;
        TRY(pjsua_acc_set_registration(line_id,PJ_FALSE));
        for(int i=0;i<550 && !released && status<300;i++) pjsua_handle_events(20);
        printf("unregister=%d released=%d\n",status,released);
    }
    pjsua_destroy2(PJSUA_DESTROY_NO_NETWORK);
    return (registered && released)?0:3;
}
