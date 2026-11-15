"""Resumen reproducible de C2; lee originales, sin acceder a las VM."""
import csv
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'docs/evidencias/fase7'
OUT = ROOT / 'F7-C2-analisis'


def instant(s):
    return datetime.fromisoformat(s)


def mib(s):
    n, unit = re.fullmatch(r'([\d.]+)\s*([A-Za-z]+)', s.strip()).groups()
    return float(n) * {'B': 1/1048576, 'kB': 1000/1048576,
                       'MB': 1000000/1048576, 'GB': 1000000000/1048576,
                       'KiB': 1/1024, 'MiB': 1, 'GiB': 1024}[unit]


def main():
    OUT.mkdir(exist_ok=True)
    sources = list((ROOT/'F7-C2-busqueda').glob('*.json'))
    latest = {}
    for f in sorted(sources):
        d = json.loads(f.read_text())
        if d['case'] not in latest or d['started_at'] > latest[d['case']]['started_at']:
            latest[d['case']] = d
    search = [latest[k] for k in ('monolito-c10', 'monolito-c50', 's1-c10', 's1-c50')]
    for d in search:
        assert d['complete'] == 1000 == sum(d['http_codes'].values())
        assert d['postcheck_ok'] and d['tls_precheck_verified']
    exports = [json.loads(f.read_text()) for f in sorted((ROOT/'F7-C2-export').glob('workers-*.json'))]
    assert len(exports) == 2
    for d in exports:
        assert len(d['jobs']) == len({j['job_id'] for j in d['jobs']}) == 50
        assert d['states'] == {'done': 50} and d['queue_pending'] == d['queue_lag'] == 0
    windows = [(d['case'], d) for d in search] + [('export-'+str(d['workers']), d) for d in exports]
    resources, containers, quality = [], [], []
    raw = list((ROOT/'F7-C2-recursos').glob('*.jsonl'))
    for f in raw:
        rows = [json.loads(l) for l in f.read_text().splitlines()]
        quality.append({'file': f.name, 'rows': len(rows),
                        'errors': sum('error_type' in r or r.get('docker_exit', 0) != 0 for r in rows)})
        for case, d in windows:
            start, end = instant(d['started_at']), instant(d['ended_at'])
            points = [r for r in rows if start <= instant(r['started_at']) <= end and 'host_memory_total_MiB' in r]
            cpu = []
            for prev, curr in zip(rows, rows[1:]):
                a, b = instant(prev['started_at']), instant(curr['started_at'])
                if start <= a < b <= end and curr.get('host_cpu_percent') is not None:
                    cpu.append((curr['host_cpu_percent'], (b-a).total_seconds()))
            assert points and cpu, (case, f.name)
            resources.append({'case': case, 'node': points[0]['node'], 'memory_samples': len(points),
                              'cpu_samples': len(cpu), 'cpu_mean_percent': sum(v*t for v,t in cpu)/sum(t for _,t in cpu),
                              'cpu_max_percent': max(v for v,_ in cpu),
                              'memory_used_max_MiB': max(r['host_memory_total_MiB']-r['host_memory_available_MiB'] for r in points),
                              'memory_available_min_MiB': min(r['host_memory_available_MiB'] for r in points)})
            by_service = {}
            for r in points:
                if instant(r['ended_at']) > end or r['docker_exit']:
                    continue
                grouped = {}
                for c in r.get('containers', []):
                    name = c['Name'].split('.')[0]
                    values = grouped.setdefault(name, [0., 0.])
                    values[0] += float(c['CPUPerc'].rstrip('%'))
                    values[1] += mib(c['MemUsage'].split('/')[0])
                for name, values in grouped.items():
                    by_service.setdefault(name, []).append(values)
            for name, values in sorted(by_service.items()):
                containers.append({'case': case, 'node': points[0]['node'], 'service': name,
                                   'samples': len(values), 'cpu_mean_percent': sum(v[0] for v in values)/len(values),
                                   'cpu_max_percent': max(v[0] for v in values),
                                   'memory_max_MiB': max(v[1] for v in values)})
    manifest = {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sources + list((ROOT/'F7-C2-export').glob('*.json')) + raw}
    result = {'search': search, 'exports': [{k:v for k,v in d.items() if k!='jobs'} for d in exports],
              'resources': resources, 'containers': containers, 'quality': quality,
              'source_sha256': manifest}
    (OUT/'resumen.json').write_text(json.dumps(result, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    for name, data in [('recursos-nodos', resources), ('recursos-contenedores', containers)]:
        with (OUT/(name+'.csv')).open('w', newline='', encoding='utf-8') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(data[0])); writer.writeheader(); writer.writerows(data)
    for r in resources:
        print(r['case'], r['node'], 'n=', r['cpu_samples'], 'CPU media/max=', round(r['cpu_mean_percent'],1), round(r['cpu_max_percent'],1),
              'RAM max/disp min MiB=', round(r['memory_used_max_MiB']), round(r['memory_available_min_MiB']))
    print('Calidad:', quality)
    print('Salida:', OUT)


if __name__ == '__main__':
    main()
