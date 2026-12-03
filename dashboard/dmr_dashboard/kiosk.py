"""Unprivileged kiosk with a private browser pipe, never a TCP debug listener."""
from collections import deque
import json
import logging
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import threading
import time
from urllib.parse import urljoin
from urllib.request import ProxyHandler, build_opener
try:
    import fcntl
except ImportError:
    fcntl=None

LOG=logging.getLogger('dmr-kiosk')

class BrowserPipe:
    """NUL-delimited CDP messages over an unnamed local socket pair."""
    def __init__(self, sock):
        self.sock=sock
        self.pending=b''
        self.messages=deque()
        self.events=deque(maxlen=128)
        self.sequence=0

    def receive(self, timeout):
        if self.messages:
            return self.messages.popleft()
        deadline=time.monotonic()+timeout
        while not self.messages:
            if not select.select([self.sock],[],[],max(0,deadline-time.monotonic()))[0]:
                raise TimeoutError('Browser response timeout')
            data=self.sock.recv(65536)
            if not data:
                raise EOFError('Browser pipe closed')
            self.pending+=data
            if len(self.pending)>1024*1024:
                raise ValueError('Browser message exceeds limit')
            parts=self.pending.split(b'\0')
            self.pending=parts.pop()
            for item in parts:
                if item:self.messages.append(json.loads(item))
        return self.messages.popleft()

    def call(self, method, params=None, session=None, timeout=2):
        self.sequence+=1
        wanted=self.sequence
        message={'id':wanted,'method':method,'params':params or {}}
        if session:message['sessionId']=session
        self.sock.settimeout(timeout)
        self.sock.sendall(json.dumps(message).encode()+b'\0')
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            reply=self.receive(deadline-time.monotonic())
            if reply.get('id')==wanted:
                if 'error' in reply:raise RuntimeError('Browser command rejected')
                return reply.get('result',{})
            if 'method' in reply:self.events.append(reply)
        raise TimeoutError('Browser command timeout')

    def pump(self, timeout=.1):
        try:
            message=self.receive(timeout)
            if 'method' in message:self.events.append(message)
        except TimeoutError:
            pass

    def close(self):
        self.sock.close()

def browser_arguments(profile):
    return ['--kiosk','--guest','--password-store=basic',
            '--user-data-dir='+str(profile),'--no-first-run',
            '--no-default-browser-check','--remote-debugging-pipe','about:blank']

def launch_browser(browser, profile):
    parent,child=socket.socketpair()
    descriptor=fcntl.fcntl(child.fileno(),fcntl.F_DUPFD_CLOEXEC,10)
    child.close()
    try:
        # The fixed shell program only maps a numeric fd; all browser arguments
        # stay separate argv values. No preexec callback or global fd mutation.
        command=['/bin/bash','-c','exec 3<&"$1" 4>&"$1"; shift; exec "$@"',
                 'dmr-kiosk-pipe',str(descriptor),browser,*browser_arguments(profile)]
        process=subprocess.Popen(command,stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            pass_fds=(descriptor,),start_new_session=True)
    except BaseException:
        parent.close()
        raise
    finally:
        os.close(descriptor)
    return process,BrowserPipe(parent)

def stop_browser(process):
    try:os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:pass
    try:process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        process.wait(timeout=5)

def supervise(process, pipe, url, stop, startup_timeout, navigate_interval):
    ready=False
    discover=False
    target=None
    session=None
    navigated=0
    deadline=time.monotonic()+startup_timeout
    expression='location.href === '+json.dumps(url)+' && document.readyState === "complete" && document.documentElement.dataset.dmrReady === "1"'
    while not stop.is_set() and process.poll() is None:
        if not ready and time.monotonic()>=deadline:
            LOG.warning('Dashboard startup timed out; restarting browser')
            return
        while pipe.events:
            event=pipe.events.popleft()
            name=event.get('method')
            params=event.get('params',{})
            ours=(target is not None and params.get('targetId')==target) or (session and event.get('sessionId')==session)
            if ours and name in ('Target.targetCrashed','Inspector.targetCrashed'):
                LOG.warning('Browser page crashed; restarting')
                return
            if ours and name=='Target.targetDestroyed':
                if ready:return
                target=session=None
        try:
            if not discover:
                pipe.call('Target.setDiscoverTargets',{'discover':True})
                discover=True
            if ready:
                pipe.pump(.1)
                continue
            if target is None:
                targets=pipe.call('Target.getTargets').get('targetInfos',[])
                page=next((t for t in targets if t.get('type')=='page'),None)
                if not page:
                    stop.wait(.2)
                    continue
                target=page['targetId']
            if session is None:
                session=pipe.call('Target.attachToTarget',{'targetId':target,'flatten':True})['sessionId']
                navigated=0
            if time.monotonic()-navigated>=navigate_interval:
                pipe.call('Page.navigate',{'url':url},session)
                navigated=time.monotonic()
            result=pipe.call('Runtime.evaluate',{'expression':expression,'returnByValue':True},session)
            if result.get('result',{}).get('value') is True:
                LOG.info('Dashboard is ready')
                ready=True
                pipe.call('Target.detachFromTarget',{'sessionId':session})
                session=None
        except (TimeoutError,RuntimeError):
            # Contexts can disappear while a navigation commits. Keep retrying
            # within the startup deadline, without treating a request URL as ready.
            pass
        stop.wait(.1)

def run(*,runtime_dir=None,browser='chromium',url='http://127.0.0.1:8080/screen',
        startup_timeout=180,retry_delay=3,navigate_interval=10,stop=None):
    if fcntl is None:raise RuntimeError('The kiosk runs on Linux')
    stop=stop or threading.Event()
    runtime=Path(runtime_dir or os.environ['XDG_RUNTIME_DIR'])
    if not runtime.is_dir() or runtime.stat().st_uid!=os.getuid():
        raise RuntimeError('A runtime directory owned by the screen user is required')
    with (runtime/'dmr-kiosk.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return 0
        profile=runtime/'dmr-kiosk-profile'
        profile.mkdir(mode=0o700,exist_ok=True)
        profile.chmod(0o700)
        opener=build_opener(ProxyHandler({}))
        while not stop.is_set():
            try:
                with opener.open(urljoin(url,'/api/health'),timeout=3) as response:
                    if response.status!=200:raise OSError('Dashboard unavailable')
            except OSError:
                stop.wait(retry_delay)
                continue
            process=pipe=None
            try:
                process,pipe=launch_browser(browser,profile)
                supervise(process,pipe,url,stop,startup_timeout,navigate_interval)
            except (OSError,EOFError,ValueError):
                LOG.warning('Browser connection closed; retrying')
            finally:
                if pipe is not None:pipe.close()
                if process is not None:stop_browser(process)
            stop.wait(retry_delay)
    return 0

def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO,format='[dmr-kiosk] %(message)s')
    stop=threading.Event()
    for name in (signal.SIGTERM,signal.SIGINT):
        signal.signal(name,lambda *_:stop.set())
    return run(stop=stop)

if __name__=='__main__':raise SystemExit(main())