"""Read-only Linux Genesis snapshot. No credentials, network requests or mutations."""
import argparse
import csv
import json
import math
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def command(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=5, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return None


def numeric(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (ValueError, TypeError):
        return None


def cpu_ticks():
    line = (read('/proc/stat') or '').splitlines()
    if not line or not line[0].startswith('cpu '):
        return None
    values = [int(v) for v in line[0].split()[1:9]]
    return sum(values), values[3] + values[4]


def network(interface):
    # Deliberately measure a configured interface, not double-count tunnels.
    if not interface or not re.fullmatch(r'[A-Za-z0-9_.-]{1,15}', interface):
        return None
    if interface in ('.', '..'):
        return None
    root = Path('/sys/class/net') / interface / 'statistics'
    rx, tx = read(root / 'rx_bytes'), read(root / 'tx_bytes')
    return (int(rx), int(tx)) if rx is not None and tx is not None else None


def gpu_rows(raw):
    if not raw:
        return None
    fields = ('name', 'util_pct', 'vram_used_mib', 'vram_total_mib', 'temp_c', 'board_w')
    result = []
    for row in csv.reader(raw.splitlines(), skipinitialspace=True):
        if len(row) != len(fields):
            return None
        result.append(dict(zip(fields, [row[0], *map(numeric, row[1:])])))
    return result


def collect(node, storage, interface, ups=None, interval=1.0):
    if not re.fullmatch(r'GN-[0-9]{2,4}', node):
        raise ValueError('invalid node identity')
    first_cpu, first_net = cpu_ticks(), network(interface)
    start = time.monotonic()
    time.sleep(interval)
    elapsed = time.monotonic() - start
    end_cpu, end_net = cpu_ticks(), network(interface)
    cpu = None
    if first_cpu and end_cpu and end_cpu[0] > first_cpu[0]:
        cpu = round(100 * (1 - (end_cpu[1]-first_cpu[1])/(end_cpu[0]-first_cpu[0])), 2)
    net = None
    if first_net and end_net and all(b >= a for a,b in zip(first_net,end_net)):
        net = dict(zip(('rx_mbps','tx_mbps'), [round((b-a)*8/elapsed/1e6,3) for a,b in zip(first_net,end_net)]))
    mem = {}
    for line in (read('/proc/meminfo') or '').splitlines():
        key, _, val = line.partition(':')
        if key in ('MemTotal','MemAvailable'):
            mem[key] = int(val.split()[0])*1024
    memory = {'total_bytes':mem['MemTotal'],'used_bytes':mem['MemTotal']-mem['MemAvailable']} if len(mem)==2 else None
    try:
        # Missing/unmounted target must not silently report the root disk.
        if not Path(storage).is_mount():
            disk = None
        else:
            usage = shutil.disk_usage(storage)
            disk = {'total_bytes': usage.total, 'used_bytes': usage.used, 'free_bytes': usage.free}
    except OSError:
        disk = None
    gpus = gpu_rows(command(['nvidia-smi','--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw','--format=csv,noheader,nounits']))
    pool = command(['zpool','list','-H','-o','health'])
    # Explicit local NUT device name; do not contact arbitrary remote hosts.
    ups_data = None
    if ups and re.fullmatch(r'[A-Za-z0-9_-]+',ups):
        raw = command(['upsc',ups+'@localhost'])
        if raw:
            values = dict(line.split(': ',1) for line in raw.splitlines() if ': ' in line)
            ups_data = {'status':values.get('ups.status'),'battery_pct':numeric(values.get('battery.charge')),
                        'runtime_s':numeric(values.get('battery.runtime')),
                        'output_real_w':numeric(values.get('ups.realpower'))}
    metrics = {'cpu_pct':cpu,'memory':memory,'gpus':gpus,'storage':disk,
               'zfs_health':pool.splitlines() if pool else None,'network':net,'ups':ups_data}
    return {'schema':1,'node':node,'observed_at':datetime.now(timezone.utc).isoformat(),
            'source':'local_snapshot','metrics':metrics,
            'sources':{k:'checked' if v is not None else 'unavailable' for k,v in metrics.items()},
            'workloads':None,'cloud_gateway':None,'wall_power_w':None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', default='GN-01')
    parser.add_argument('--storage', default='/srv/neoh-vault')
    parser.add_argument('--interface', default=None)
    parser.add_argument('--ups', default=None)
    args = parser.parse_args()
    print(json.dumps(collect(args.node,args.storage,args.interface,args.ups),allow_nan=False,indent=2))


if __name__ == '__main__':
    main()
