"""Strict read-only userspace and board admission for runtime migration.

Independent of the installed application and frozen runtime. No firmware probe
writes, service operations, network calls or executable os-release parsing.
"""
import os
from pathlib import Path
import platform
import re
import shlex
import stat
import struct
import subprocess
from runtime_bundle import RuntimeBundleError, regular

class DeviceError(RuntimeBundleError):pass


def fixed(root,name):
    path=Path(root)
    for item in Path(name).parts:
        if item in ('/','','.','..'):raise DeviceError('Invalid device identity path')
        path=path/item
        info=path.lstat()
        if stat.S_ISLNK(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022:
            raise DeviceError('Untrusted device identity path')
    return path


def elf(path):
    fd=os.open(path,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid() or info.st_mode&0o022:
            raise DeviceError('Untrusted running interpreter')
        raw=os.read(fd,64)
    finally:os.close(fd)
    if (len(raw)!=64 or raw[:6]!=b'\x7fELF\x02\x01' or raw[6]!=1
        or struct.unpack_from('<H',raw,16)[0] not in (2,3)
        or struct.unpack_from('<H',raw,18)[0]!=183):raise DeviceError('ARM64 userspace interpreter is required')


def probe(root=Path('/'),*,runner=None,kernel_arch=None,pointer_bytes=None,executable=None):
    root=Path(root).absolute()
    regular(fixed(root,'etc/dmr-headless-image'),4096,trusted=True)
    arch=platform.machine() if kernel_arch is None else kernel_arch
    width=struct.calcsize('P') if pointer_bytes is None else pointer_bytes
    if arch not in ('aarch64','arm64') or type(width) is not int or width!=8:
        raise DeviceError('ARM64 kernel and userspace are required')
    if executable is None:
        # /proc/self/exe identifies this process, not a replaceable PATH command.
        executable=Path('/proc/self/exe').resolve(strict=True)
    executable=Path(executable)
    if not executable.is_relative_to(root):raise DeviceError('Interpreter escaped device root')
    elf(fixed(root,str(executable.relative_to(root))))
    dpkg=fixed(root,'usr/bin/dpkg')
    info=dpkg.stat()
    if not stat.S_ISREG(info.st_mode) or not info.st_mode&0o111:raise DeviceError('Device package architecture is unavailable')
    result=(runner or subprocess.run)([str(dpkg),'--print-architecture'],check=True,capture_output=True,text=True,timeout=5,env={'PATH':'/usr/bin:/bin','LANG':'C'})
    if result.returncode or len(result.stdout)>128 or result.stdout.strip()!='arm64':raise DeviceError('ARM64 package userspace is required')
    data=regular(fixed(root,'sys/firmware/devicetree/base/compatible'),4096,trusted=True)
    if not data.endswith(b'\0'):raise DeviceError('Device tree compatibility is unavailable')
    try:compatible=[v.decode('ascii') for v in data[:-1].split(b'\0')]
    except UnicodeError:raise DeviceError('Invalid device tree compatibility') from None
    if (not 1<=len(compatible)<=16 or len(set(compatible))!=len(compatible)
        or any(not re.fullmatch('[a-z0-9,+_.-]{1,100}',v) for v in compatible)):
        raise DeviceError('Invalid device tree compatibility')
    model=regular(fixed(root,'sys/firmware/devicetree/base/model'),1024,trusted=True)
    try:model=model.decode('utf-8').rstrip('\0\r\n')
    except UnicodeError:raise DeviceError('Invalid board model') from None
    if not 1<=len(model)<=160 or any(ord(c)<32 for c in model):raise DeviceError('Invalid board model')
    # Debian's standard /etc/os-release alias is the only admitted symlink.
    release=root/'etc/os-release';fixed(root,'etc')
    if release.is_symlink():
        if release.resolve(strict=True)!=root/'usr/lib/os-release':raise DeviceError('Unexpected OS release alias')
        release=fixed(root,'usr/lib/os-release')
    else:release=fixed(root,'etc/os-release')
    values={}
    for line in regular(release,16384,trusted=True).decode('utf-8').splitlines():
        key,separator,value=line.partition('=')
        if not separator or key not in ('ID','VERSION_ID'):continue
        if key in values:raise DeviceError('Duplicate OS identity field')
        try:parts=shlex.split(value,comments=True)
        except ValueError:raise DeviceError('Invalid OS identity') from None
        if len(parts)!=1:raise DeviceError('Invalid OS identity')
        values[key]=parts[0]
    if (set(values)!={'ID','VERSION_ID'} or not re.fullmatch('[a-z0-9._-]{1,100}',values['ID'])
        or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*',values['VERSION_ID'])):
        raise DeviceError('System major version is unavailable')
    return {'model':model,'compatible':compatible,'architecture':'arm64','os_id':values['ID'],'os_major':values['VERSION_ID'].split('.')[0]}


def require_target(manifest,device):
    if not any(t['compatible'] in device['compatible'] and all(t[k]==device[k] for k in ('architecture','os_id','os_major')) for t in manifest['targets']):
        raise DeviceError('Runtime package does not match board, userspace architecture or OS major')
