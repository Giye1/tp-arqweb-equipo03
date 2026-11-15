"""F7-E7: una cohorte real de 50 jobs; solo API de S3 y lectura de cola."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import socket
import time

TOTAL = 50


def stamp():
    return datetime.now(timezone.utc).isoformat()


def say(*args):
    print(stamp(), *args, flush=True)


def public_job(job):
    # Nunca exportar la URL prefirmada ni su firma a logs/resultados.
    result = {key: job[key] for key in ('job_id', 'state', 'created_at', 'updated_at', 'format')}
    if job.get('file'):
        result['size_bytes'] = job['file']['size_bytes']
        result['content_type'] = job['file']['content_type']
    if job.get('failure'):
        result['failure_code'] = job['failure'].get('code')
    return result


def completion_rate(done, seconds):
    assert seconds > 0
    return done*60/seconds


def main():
    import redis
    expected = int(os.environ['EXPECTED_WORKERS'])
    run = os.environ['C2_RUN_ID']
    assert expected in (1, 3)
    assert run.isalnum()
    key = Path('/run/secrets/export_api_key').read_text().strip()
    password = Path('/run/secrets/export_redis_password').read_text().strip()
    queue = redis.Redis(host='cna_export_redis', port=6379, password=password,
                        decode_responses=True, socket_connect_timeout=3, socket_timeout=5)

    def request(method, path, body=None, rid=None, ident=None, host='cna_export'):
        c = http.client.HTTPConnection(host, 8000, timeout=15)
        try:
            headers = {'X-API-Key': key, 'X-Request-ID': rid or 'C2-export-probe-'+run}
            if ident: headers['Idempotency-Key'] = ident
            payload = None
            if body is not None:
                headers['Content-Type'] = 'application/json'
                payload = json.dumps(body).encode()
            c.request(method, path, payload, headers)
            r = c.getresponse()
            data = r.read()
            assert r.status in (200, 202), 'API exportacion HTTP '+str(r.status)
            return r.status, json.loads(data)
        finally:
            c.close()

    say('F7-E7 PREPARACION: workers esperados:', expected, '; 50 jobs PDF de pagina 3.')
    memory = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
              if line.startswith(('MemTotal:', 'MemAvailable:'))}
    assert memory['MemAvailable'] >= 256*1024, 'RAM disponible menor a 256 MiB; no crear jobs.'
    ready_ips = []
    all_ready = False
    deadline = time.monotonic()+180
    while time.monotonic() < deadline:
        ready_ips = []
        try:
            ips = sorted({row[4][0] for row in socket.getaddrinfo('tasks.cna_export_worker', 8000,
                          family=socket.AF_INET, type=socket.SOCK_STREAM)})
            if len(ips) == expected:
                for ip in ips:
                    status, body = request('GET', '/readyz', host=ip)
                    if status == 200 and body.get('status') == 'ready': ready_ips.append(ip)
                status, body = request('GET', '/readyz')
                if len(ready_ips) == expected and status == 200 and body.get('status') == 'ready':
                    all_ready = True
                    break
        except (OSError, AssertionError, ValueError):
            pass
        say('Esperando workers/API listos:', len(ready_ips), '/', expected)
        time.sleep(3)
    assert all_ready, 'Workers o API no listos; no se crean jobs.'
    groups = queue.xinfo_groups('export:jobs')
    group = next(row for row in groups if row['name'] == 'export-workers-v1')
    assert group['pending'] == 0 and group.get('lag') == 0, 'Hay jobs previos pendientes; no mezclar cohortes.'
    say('Workers /readyz HTTP 200:', json.dumps(ready_ips))
    say('CARGA EXPORT ACTIVA: workers=', expected, '; rafaga 50 jobs, 5 conexiones de envio.')
    started_at, started = stamp(), time.monotonic()

    def create(index):
        rid = 'C2-export-'+run+'-'+str(index).zfill(2)
        code, job = request('POST', '/v2/exports', {'page_id': 3, 'format': 'pdf'}, rid, rid)
        assert code == 202
        return dict(job_id=job['job_id'], request_id=rid)

    with ThreadPoolExecutor(max_workers=5) as pool:
        cohort = list(pool.map(create, range(1, TOTAL+1)))
    assert len({row['job_id'] for row in cohort}) == TOTAL
    enqueue_seconds = time.monotonic()-started
    say('50 POST confirmados con HTTP 202; encolado en %.3f s.' % enqueue_seconds)
    jobs, first_seen_done = {}, {}

    def fetch(row):
        code, job = request('GET', '/v2/exports/'+row['job_id'], rid=row['request_id'])
        assert code == 200 and job['job_id'] == row['job_id']
        return public_job(job)

    deadline = started+480
    with ThreadPoolExecutor(max_workers=6) as pool:
        while time.monotonic() < deadline:
            fresh = list(pool.map(fetch, cohort))
            observed = time.monotonic()-started
            for row in fresh:
                jobs[row['job_id']] = row
                if row['state'] == 'done': first_seen_done.setdefault(row['job_id'], observed)
            counts = Counter(row['state'] for row in fresh)
            assert set(counts) <= {'queued', 'running', 'done', 'failed'}
            say('workers=', expected, '; t=%.3fs' % observed, '; estados:', json.dumps(dict(counts)))
            if counts['done']+counts['failed'] == TOTAL: break
            time.sleep(1)
    elapsed = time.monotonic()-started
    final = Counter(row['state'] for row in jobs.values())
    group = next(row for row in queue.xinfo_groups('export:jobs') if row['name'] == 'export-workers-v1')
    records = []
    for row in cohort:
        result = dict(jobs.get(row['job_id'], row), request_id=row['request_id'])
        if row['job_id'] in first_seen_done: result['observed_done_seconds'] = first_seen_done[row['job_id']]
        records.append(result)
    result = dict(run=run, workers=expected, total=TOTAL, source_page_id=3, format='pdf',
        transport='HTTP privado en red overlay; API desacoplada del worker',
        sender_connections=5, ready_worker_ips=ready_ips, started_at=started_at, ended_at=stamp(),
        seconds=elapsed, enqueue_seconds=enqueue_seconds, states=dict(final),
        done_per_minute_normalized=completion_rate(final['done'], elapsed),
        done_observed_in_first_60s=sum(value <= 60 for value in first_seen_done.values()),
        queue_pending=group['pending'], queue_lag=group.get('lag'))
    for record in records:
        print('C2_EXPORT_JOB='+json.dumps(record), flush=True)
    print('C2_EXPORT_RESULT='+json.dumps(result), flush=True)
    assert final['done'] == TOTAL and final['failed'] == 0, 'La cohorte no termino 50/50; conservar resultado parcial.'
    assert group['pending'] == 0 and group.get('lag') == 0, 'La cola no quedo drenada.'
    assert all(row.get('size_bytes', 0) > 0 and row.get('content_type') == 'application/pdf' for row in records)
    say('COHORTE COMPLETA:', expected, 'workers; 50/50 done; %.3f s; %.2f jobs/min normalizados.' % (elapsed, result['done_per_minute_normalized']))


if __name__ == '__main__': main()
