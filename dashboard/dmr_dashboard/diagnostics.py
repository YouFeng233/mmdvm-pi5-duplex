"""Read the current Host invocation's initialization evidence, without opening UART."""
import re
import subprocess
import time


def modem_status(settings):
    result={'open':False,'connection':'uart','port':settings['uart_port'],'speed':settings['uart_speed'],
            'source':'current_host_journal','received':time.time()}
    try:
        proc=subprocess.run(['systemctl','show','mmdvm-dmr-host.service','--property=InvocationID','--property=ActiveState'],capture_output=True,text=True,timeout=2,check=True)
        values=dict(line.split('=',1) for line in proc.stdout.splitlines() if '=' in line)
        invocation=values.get('InvocationID','')
        if values.get('ActiveState')!='active' or not re.fullmatch('[0-9a-f]{32}',invocation):
            result['problem']='host_not_active';return result
        proc=subprocess.run(['journalctl','_SYSTEMD_INVOCATION_ID='+invocation,'--no-pager','-o','cat','--grep=MMDVM protocol version|Starting protocol handlers|NAK to the SET_FREQ|NAK to the SET_CONFIG|Cannot read the modem|Unable to read the modem','-n','20'],capture_output=True,text=True,timeout=2,check=True)
        for line in proc.stdout.splitlines():
            match=re.search(r'MMDVM protocol version: (\d+), description: (.+)',line)
            if match:result.update(protocol=int(match[1]),description=match[2][:240])
            if 'Starting protocol handlers' in line:result['open']=True;result.pop('problem',None)
            if 'NAK to the SET_FREQ' in line:result.update(open=False,problem='freq')
            if 'NAK to the SET_CONFIG' in line:result.update(open=False,problem='config')
        return result
    except (OSError,ValueError,subprocess.SubprocessError):
        return {'open':False,'problem':'diagnostics_unavailable','received':time.time()}
