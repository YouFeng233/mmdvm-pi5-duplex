"""Fixed Pi fan profiles; never change critical trips or disable thermal control."""
import json
from pathlib import Path

PROFILES={'balanced':(45000,50000,55000,60000),'cool':(40000,43000,46000,50000),'performance':(35000,38000,42000,46000)}


def apply(profile,zone=Path('/sys/class/thermal/thermal_zone0')):
    if not isinstance(profile,str) or profile not in PROFILES:raise ValueError('Unsupported fan profile')
    paths=[zone/('trip_point_'+str(i)+'_temp') for i in range(1,5)]
    for i in range(1,5):
        if (zone/('trip_point_'+str(i)+'_type')).read_text().strip()!='active':
            raise ValueError('Expected four active fan trips; refusing other thermal zones')
    before=[p.read_text() for p in paths]
    try:
        for path,value in zip(paths,PROFILES[profile]):path.write_text(str(value))
    except Exception:
        for path,value in zip(paths,before):
            try:path.write_text(value)
            except OSError:pass
        raise
    return {'profile':profile,'thresholds_celsius':[v//1000 for v in PROFILES[profile]]}


def main(path=Path('/etc/mmdvm-dmr/Fan.json'),zone=Path('/sys/class/thermal/thermal_zone0')):
    config=json.loads(path.read_text()) if path.exists() else {'profile':'cool'}
    if not all((zone/('trip_point_'+str(i)+'_type')).exists() and (zone/('trip_point_'+str(i)+'_type')).read_text().strip()=='active' for i in range(1,5)):
        print(json.dumps({'profile':config['profile'],'state':'unavailable','reason':'Four active fan trips are not exposed by this hardware'}));return
    print(json.dumps(apply(config['profile'],zone)))

if __name__=='__main__':main()
