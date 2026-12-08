"""Read the current Host invocation's connection evidence, without opening UART."""
import re
import subprocess
import time


# Match the pinned Host's real messages, including in-process modem resets.
# Only completed initialization/recovery proves readiness; firmware discovery alone does not.
READY = ('Starting protocol handlers', 'The modem is answering again')
FAILURES = {
    'Opening the MMDVM': 'initializing',
    'Closing the MMDVM': 'closed',
    'No reply from the modem for some time, resetting it': 'no_reply',
    'Error when reading from the modem': 'read',
    'Unable to read the firmware version after six attempts': 'firmware',
    'Cannot read the modem': 'read',
    'Unable to read the modem': 'read',
    'NAK to the SET_FREQ': 'freq',
    'NAK to the SET_CONFIG': 'config',
}
JOURNAL_PATTERN = '|'.join(('MMDVM protocol version', *READY, *FAILURES))


def modem_status(settings):
    result={'open':None,'problem':'connection_evidence_unavailable','connection':'uart','port':settings['uart_port'],'speed':settings['uart_speed'],
            'source':'current_host_journal','received':time.time()}
    try:
        proc=subprocess.run(['systemctl','show','mmdvm-dmr-host.service','--property=InvocationID','--property=ActiveState'],capture_output=True,text=True,timeout=2,check=True)
        values=dict(line.split('=',1) for line in proc.stdout.splitlines() if '=' in line)
        invocation=values.get('InvocationID','')
        if values.get('ActiveState')!='active' or not re.fullmatch('[0-9a-f]{32}',invocation):
            result.update(open=False,problem='host_not_active');return result
        proc=subprocess.run(['journalctl','_SYSTEMD_INVOCATION_ID='+invocation,'--no-pager','--reverse','-o','cat','--grep='+JOURNAL_PATTERN,'-n','20'],capture_output=True,text=True,timeout=2,check=False)
        # journalctl uses 1 for no matches; absence of retained evidence is unknown,
        # not proof that the UART connection failed. Never retain an old success.
        if proc.returncode != 0 and not (proc.returncode == 1 and not proc.stdout.strip() and not proc.stderr.strip()):
            raise ValueError('Journal diagnostic query failed')
        # Explicit --reverse makes ordering stable; replay oldest to newest.
        for line in reversed(proc.stdout.splitlines()):
            match=re.search(r'MMDVM protocol version: (\d+), description: (.+)',line)
            if match:
                result.update(protocol=int(match[1]),description=match[2][:240])
                if result['open'] is None:result.update(open=False,problem='initializing')
            if any(marker in line for marker in READY):
                result['open']=True;result.pop('problem',None)
            for marker,problem in FAILURES.items():
                if marker in line:result.update(open=False,problem=problem)
        return result
    except (OSError,ValueError,subprocess.SubprocessError):
        result.update(open=None,problem='diagnostics_unavailable');return result
