#!/usr/bin/env python3
"""Verify the actual distro broker plus installed snippet in an offline image."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

root=Path(sys.argv[1]).resolve()
assert (root/'etc/dmr-image.json').is_file()
report=Path(sys.argv[2])
subprocess.run(['chroot',str(root),'install','-d','-o','mosquitto','-g','mosquitto','/run/mosquitto'],check=True)
with report.with_suffix('.log').open('wb') as log:
    broker=subprocess.Popen(['chroot',str(root),'/usr/sbin/mosquitto','-c','/etc/mosquitto/mosquitto.conf'],stdout=log,stderr=subprocess.STDOUT)
    result={'actual_distribution_config':True,'listener':False,'clean_exit':False}
    try:
        for _ in range(100):
            if broker.poll() is not None:
                raise RuntimeError('Broker exited before accepting connections; inspect startup log')
            try:
                with socket.create_connection(('127.0.0.1',1883),timeout=.2):
                    result['listener']=True
                break
            except OSError:
                time.sleep(.1)
        if not result['listener']:
            raise RuntimeError('Broker did not start within 10 seconds')
    finally:
        if broker.poll() is None:
            broker.terminate()
        result['clean_exit']=broker.wait(timeout=10)==0
        result['passed']=all(result.values())
        report.write_text(json.dumps(result,indent=2)+'\n')
    assert result['passed'],result