"""Resolve only the two known program paths inside a mounted factory image."""
import os
from pathlib import Path


def core_path(root,name):
    if name not in ('MMDVM-Host','DMRGateway'):raise ValueError('Unknown core binary')
    root=Path(root);path=root/'usr/local/bin'/name
    if path.is_symlink():
        expected='/opt/dmr-dashboard/dmr_dashboard/native/'+name
        if os.readlink(path)!=expected:raise ValueError('Unexpected native program link')
        path=root/expected.lstrip('/')
    current=root
    for part in path.relative_to(root).parts:
        current=current/part
        if current.is_symlink():raise ValueError('Nested link in native image path')
    if not path.is_file():raise ValueError('Native image program missing')
    return path
