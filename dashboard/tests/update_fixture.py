from pathlib import Path


def pi5(root):
    root=Path(root)
    path=root/'sys/firmware/devicetree/base';path.mkdir(parents=True,exist_ok=True)
    (path/'compatible').write_bytes(b'raspberrypi,5-model-b\0brcm,bcm2712\0')
    (path/'model').write_bytes(b'Raspberry Pi 5 Model B Rev 1.0\0')
    (root/'etc').mkdir(exist_ok=True)
    (root/'etc/os-release').write_text('ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\nPRETTY_NAME="Debian GNU/Linux 13"\n')
