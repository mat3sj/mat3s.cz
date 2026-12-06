#!/usr/bin/env python3
"""Collect the droplet's usage into stats.json for the page mat3s.cz/stav.

Runs every 5 minutes from mat3s-stats.timer, as root (it asks Docker about the containers).
Standard library only. Values that change between runs (CPU, transfer) are computed from the
counters saved in STATE by the previous run, so CPU is the average over the last 5 minutes,
not a single instant.
"""
import json
import os
import re
import socket
import ssl
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(os.environ.get('STATS_OUT', '/srv/static/mat3s.cz/stav/stats.json'))
STATE = Path(os.environ.get('STATS_STATE', '/var/lib/mat3s-stats/state.json'))
CADDYFILE = Path('/srv/edge/Caddyfile')
BACKUPS = Path('/srv/backups')
IFACE = 'eth0'

# DigitalOcean's basic 1 GB droplet includes 1000 GiB of outbound transfer a month; inbound is free.
TRANSFER_LIMIT = 1000 * 1024**3
HISTORY_SECONDS = 7 * 24 * 3600


def read_meminfo():
    info = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, value = line.split(':', 1)
        info[key] = int(value.split()[0]) * 1024
    return {
        'total': info['MemTotal'],
        'used': info['MemTotal'] - info['MemAvailable'],
        'swap_total': info['SwapTotal'],
        'swap_used': info['SwapTotal'] - info['SwapFree'],
    }


def read_cpu_counters():
    # user nice system idle iowait irq softirq steal
    fields = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    return {'total': sum(fields), 'idle': fields[3] + fields[4], 'steal': fields[7]}


def cpu_usage(now, before):
    if not before:
        return None
    total = now['total'] - before['total']
    if total <= 0:
        return None
    return {
        'percent': round(100 * (total - (now['idle'] - before['idle'])) / total, 1),
        # Time the hypervisor gave to other droplets: high steal means a noisy neighbour, not our load.
        'steal_percent': round(100 * (now['steal'] - before['steal']) / total, 1),
    }


def read_net_counters():
    for line in Path('/proc/net/dev').read_text().splitlines():
        name, _, data = line.partition(':')
        if name.strip() == IFACE:
            values = data.split()
            return {'rx': int(values[0]), 'tx': int(values[8])}
    return {'rx': 0, 'tx': 0}


def update_transfer(state, net, now):
    """Add the bytes since the last run to this month's totals; counters restart at zero on reboot."""
    month = now.strftime('%Y-%m')
    transfer = state.get('transfer')
    if not transfer or transfer['month'] != month:
        transfer = {'month': month, 'rx': 0, 'tx': 0, 'since': now.isoformat(timespec='seconds')}
    last = state.get('net')
    delta = {'rx': 0, 'tx': 0}
    if last:
        for key in ('rx', 'tx'):
            delta[key] = net[key] - last[key] if net[key] >= last[key] else net[key]
            transfer[key] += delta[key]
    state['transfer'], state['net'] = transfer, net
    return transfer, delta['tx']


def run_json_lines(*cmd):
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


UNITS = {'B': 1, 'KB': 1e3, 'MB': 1e6, 'GB': 1e9, 'KIB': 1024, 'MIB': 1024**2, 'GIB': 1024**3}


def parse_size(text):
    match = re.match(r'([\d.]+)\s*([A-Za-z]+)', text.strip())
    return round(float(match[1]) * UNITS.get(match[2].upper(), 1)) if match else 0


def read_containers():
    try:
        ids = subprocess.run(['docker', 'ps', '-aq'], capture_output=True, text=True, timeout=30, check=True).stdout.split()
        if not ids:
            return []
        inspected = json.loads(subprocess.run(['docker', 'inspect', *ids], capture_output=True, text=True,
                                              timeout=30, check=True).stdout)
        stats = {s['Name']: s for s in run_json_lines('docker', 'stats', '--no-stream', '--format', '{{json .}}')}
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
        return {'error': str(exc)}
    containers = []
    for c in inspected:
        name = c['Name'].lstrip('/')
        s = stats.get(name, {})
        containers.append({
            'name': name,
            'state': c['State']['Status'],
            'health': (c['State'].get('Health') or {}).get('Status'),
            'started_at': c['State']['StartedAt'],
            'restarts': c['RestartCount'],
            'cpu_percent': float(s.get('CPUPerc', '0%').rstrip('%') or 0),
            'mem': parse_size(s.get('MemUsage', '0B').split('/')[0]),
        })
    return sorted(containers, key=lambda c: -c['mem'])


def site_domains():
    """Every site the shared Caddy serves, from the addresses that open its blocks."""
    try:
        text = CADDYFILE.read_text()
    except OSError:
        return []
    domains = []
    for line in text.splitlines():
        match = re.match(r'^([a-z0-9.-]+\.[a-z]{2,})\s*\{', line)
        if match:
            domains.append(match[1])
    return domains


def check_site(domain):
    """HTTP status, response time and certificate expiry, asked of the local Caddy with the site's name."""
    result = {'domain': domain}
    started = time.monotonic()
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection(('127.0.0.1', 443), timeout=10) as raw, \
                ctx.wrap_socket(raw, server_hostname=domain) as tls:
            not_after = tls.getpeercert()['notAfter']
            result['cert_expires'] = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), timezone.utc).isoformat()
            tls.sendall(f'HEAD / HTTP/1.1\r\nHost: {domain}\r\nUser-Agent: mat3s-stats\r\nConnection: close\r\n\r\n'.encode())
            status_line = tls.recv(256).split(b'\r\n', 1)[0].decode(errors='replace')
            result['status'] = int(status_line.split()[1])
            result['ms'] = round(1000 * (time.monotonic() - started))
    except (OSError, ssl.SSLError, ValueError, IndexError) as exc:
        result['error'] = str(exc)
    return result


def read_backups():
    """Newest backup of every app: one folder per app in BACKUPS (see backup/backup.sh)."""
    if not BACKUPS.is_dir():
        return None
    apps = []
    for folder in sorted(p for p in BACKUPS.iterdir() if p.is_dir()):
        files = [f for f in folder.iterdir() if f.is_file() and '.tmp' not in f.name]
        app = {'name': folder.name, 'count': len(files)}
        if files:
            newest = max(files, key=lambda f: f.stat().st_mtime)
            app.update({
                'bytes': sum(f.stat().st_size for f in files),
                'newest': newest.name,
                'newest_bytes': newest.stat().st_size,
                'newest_at': datetime.fromtimestamp(newest.stat().st_mtime, timezone.utc).isoformat(),
            })
        apps.append(app)
    return apps


def main():
    now = datetime.now(timezone.utc)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}

    mem = read_meminfo()
    cpu_now = read_cpu_counters()
    cpu = cpu_usage(cpu_now, state.get('cpu'))
    state['cpu'] = cpu_now
    disk = os.statvfs('/')
    disk_total = disk.f_blocks * disk.f_frsize
    disk_used = (disk.f_blocks - disk.f_bfree) * disk.f_frsize
    transfer, tx_delta = update_transfer(state, read_net_counters(), now)
    load = os.getloadavg()

    sample = [
        int(now.timestamp()),
        cpu['percent'] if cpu else None,
        round(100 * mem['used'] / mem['total'], 1),
        round(100 * mem['swap_used'] / mem['swap_total'], 1) if mem['swap_total'] else 0,
        round(100 * disk_used / disk_total, 1),
        tx_delta,
    ]
    history = [s for s in state.get('history', []) if s[0] > sample[0] - HISTORY_SECONDS] + [sample]
    state['history'] = history

    stats = {
        'generated_at': now.isoformat(timespec='seconds'),
        'interval_seconds': 300,
        'host': {
            'name': socket.gethostname(),
            'os': next((line.split('=', 1)[1].strip('"') for line in Path('/etc/os-release').read_text().splitlines()
                        if line.startswith('PRETTY_NAME=')), ''),
            'uptime_seconds': int(float(Path('/proc/uptime').read_text().split()[0])),
            'reboot_required': Path('/var/run/reboot-required').exists(),
            'cpus': os.cpu_count(),
        },
        'cpu': {**(cpu or {}), 'load': [round(v, 2) for v in load]},
        'memory': mem,
        'disk': {'total': disk_total, 'used': disk_used},
        'transfer': {**transfer, 'limit': TRANSFER_LIMIT},
        'containers': read_containers(),
        'sites': [check_site(d) for d in site_domains()],
        'backups': read_backups(),
        # [time, cpu %, memory %, swap %, disk %, bytes sent since previous sample]
        'history': history,
    }

    for path, data in ((OUT, stats), (STATE, state)):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, separators=(',', ':')))
        os.replace(tmp, path)


if __name__ == '__main__':
    main()
