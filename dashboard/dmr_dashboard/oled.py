"""Independent local I2C OLED consumer. It never controls the radio."""
import json
import logging
import signal
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from .settings import OLED_DEFAULTS, OLED_MODELS, validate_oled

CONFIG=Path('/etc/mmdvm-dmr/OLED.json')
STATUS=Path('/run/dmr-oled/status.json')

PIXEL_SHIFT_SECONDS=30
PIXEL_SHIFT_OFFSETS=((0,0),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1),(0,-1))


def shift_frame(image,phase):
    """Move by at most one pixel; clear the old position and never clip lit pixels."""
    from PIL import Image
    bounds=image.getbbox()
    if bounds is None:return image
    dx,dy=PIXEL_SHIFT_OFFSETS[phase%len(PIXEL_SHIFT_OFFSETS)]
    left,top,right,bottom=bounds
    dx=max(-left,min(dx,image.width-right));dy=max(-top,min(dy,image.height-bottom))
    moved=Image.new(image.mode,image.size,0);moved.paste(image,(dx,dy))
    return moved


def frame(state,config,size,shift_phase=0):
    from PIL import Image,ImageDraw,ImageFont,ImageOps
    image=Image.new('1',size,0);draw=ImageDraw.Draw(image)
    try:font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',10)
    except OSError:font=ImageFont.load_default()
    def text(y,value,font_size=10):
        current_font=font
        if font_size!=10:
            try:current_font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',font_size)
            except OSError:pass
        value=str(value).encode('ascii','replace').decode()
        while value and draw.textlength(value,font=current_font)>size[0]-2:value=value[:-1]
        draw.text((1,y),value,font=current_font,fill=255)
    if config['oled_test']:
        draw.rectangle((0,0,size[0]-1,size[1]-1),outline=255)
        text(2,config['oled_model'].split('_')[0].upper());text(14,'I2C '+config['oled_address'])
        if size[1]>=64:
            text(26,str(size[0])+' x '+str(size[1]))
            for x in range(2,size[0]-2,8):draw.rectangle((x,42,x+3,size[1]-4),fill=255)
    else:
        system=state.get('system') or {}
        temp=system.get('temperature')
        title=(config.get('station_callsign') or 'DMR DESK')
        text(0,title+(' '+str(round(temp))+'C' if isinstance(temp,(int,float)) else ' DMR'))
        if size[1]>=64:
            addresses=system.get('ip_addresses') or []
            text(10,addresses[0] if addresses else 'IP unavailable')
        for index in (1,2):
            call=(state.get('slots') or {}).get(str(index))
            active=bool(call and call.get('status')=='active' and state.get('broker'))
            if size[1]>=96:
                y=32+(index-1)*50
                draw.line((1,y-4,size[0]-2,y-4),fill=255)
                if not call:text(y,'TS'+str(index)+' IDLE',12)
                else:
                    text(y,'TS'+str(index)+' '+('TG' if call.get('group') else 'PC')+str(call.get('target','?')))
                    text(y+12,call.get('callsign') or '?',14)
                    text(y+30,'ID '+str(call.get('dmr_id','?'))+(' LIVE' if active else ' LAST'))
                continue
            y=10*index if size[1]==32 else 22+(index-1)*21
            if not call:text(y,'TS'+str(index)+' IDLE')
            else:
                text(y,str(index)+':'+('TG' if call.get('group') else 'PC')+str(call.get('target','?'))+' '+(call.get('callsign') or '?'))
                if size[1]>=64:text(y+10,str(call.get('dmr_id','?'))+(' LIVE' if active else ' LAST'))
    if config.get('oled_pixel_shift',True) and not config['oled_test']:image=shift_frame(image,shift_phase)
    return ImageOps.invert(image.convert('L')).convert('1') if config['oled_invert'] else image

def open_device(config,serial=None):
    from luma.core.interface.serial import i2c
    from luma.oled.device import ssd1306,sh1106,ssd1309,sh1107,ssd1327,ssd1315
    name,width,height=OLED_MODELS[config['oled_model']]
    serial=serial if serial is not None else i2c(port=config['oled_bus'],address=int(config['oled_address'],16))
    try:
        device={'ssd1306':ssd1306,'sh1106':sh1106,'ssd1309':ssd1309,'sh1107':sh1107,'ssd1327':ssd1327,'ssd1315':ssd1315}[name](serial,width=width,height=height,rotate=config['oled_rotation']//90)
        device.contrast(config['oled_brightness']*255//100)
        return device
    except Exception:
        serial.cleanup()
        raise

def read_config(path=CONFIG):
    config=dict(OLED_DEFAULTS)
    if path.exists():config.update(json.loads(path.read_text(encoding='utf-8')))
    return validate_oled(config)

def run(stop,config_path=CONFIG,status_path=STATUS,opener=None,device_factory=open_device):
    opener=opener or build_opener(ProxyHandler({}))
    status_path.parent.mkdir(parents=True,exist_ok=True)
    device=None;previous_status=None
    def status(value):
        nonlocal previous_status
        if value!=previous_status:
            temporary=status_path.with_suffix('.tmp')
            temporary.write_text(json.dumps(value,ensure_ascii=False)+'\n',encoding='utf-8')
            temporary.chmod(0o644);temporary.replace(status_path)
            logging.info('OLED: %s',value['message']);previous_status=value
    try:
        while not stop.is_set():
            try:
                config=read_config(config_path)
                if config['oled_model']=='off':
                    status({'state':'disabled','message':'OLED 已关闭'})
                    stop.wait(2);continue
                device=device_factory(config);last=None
                while not stop.is_set():
                    try:
                        with opener.open('http://127.0.0.1:8080/api/state',timeout=3) as response:state=json.load(response)
                    except Exception:state={}
                    shift_phase=int(time.monotonic()//PIXEL_SHIFT_SECONDS)
                    image=frame(state,config,(device.width,device.height),shift_phase=shift_phase);data=image.tobytes()
                    if data!=last:device.display(image.convert(device.mode));last=data
                    status({'state':'sending','message':'显示数据已发送；请观察实屏确认型号与方向','model':config['oled_model'],'address':config['oled_address'],'pixel_shift_enabled':config['oled_pixel_shift'] and not config['oled_test'],'pixel_shift_pixels':1,'pixel_shift_seconds':PIXEL_SHIFT_SECONDS,'pixel_shift_phase':shift_phase%len(PIXEL_SHIFT_OFFSETS)})
                    stop.wait(1)
            except Exception as error:status({'state':'error','message':'OLED 未就绪：'+str(error)[:200]})
            finally:
                if device:
                    try:device.cleanup()
                    except Exception:pass
                    device=None
            stop.wait(5)
    finally:
        if device:
            try:device.cleanup()
            except Exception:pass

def main():
    logging.basicConfig(level=logging.INFO,format='%(levelname)s %(message)s')
    stop=threading.Event()
    for signum in (signal.SIGTERM,signal.SIGINT):signal.signal(signum,lambda *_:stop.set())
    run(stop)

if __name__=='__main__':main()
