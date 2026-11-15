"""C3: inspección de colas sin consumir/ACK y proxy de métricas del worker."""
import asyncio
import json
import os
import socket
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import nats
import redis
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.parser import text_string_to_metric_families


def gauge(name, help_text, labels, rows):
    result = GaugeMetricFamily(name, help_text, labels=labels)
    for dimensions, value in rows:
        result.add_metric(dimensions, value)
    return result


def redis_metrics(stream, groups):
    pending, lag = [], []
    for group in groups:
        name = group['name']
        if group.get('lag') is None:
            raise ValueError('Redis no informa lag: no representarlo como cero')
        pending.append(([stream, name], group['pending']))
        lag.append(([stream, name], group['lag']))
    if not groups:
        raise ValueError('Falta grupo de consumidores Redis')
    return [gauge('cna_redis_group_pending', 'Entregados sin ACK', ['stream', 'consumer'], pending),
            gauge('cna_redis_group_lag', 'Mensajes aun no entregados al grupo', ['stream', 'consumer'], lag)]


async def nats_metrics():
    client = await nats.connect(os.getenv('NATS_URL', 'nats://nats:4222'),
                               token=Path('/run/secrets/nats_token').read_text().strip(),
                               connect_timeout=2, max_reconnect_attempts=0)
    try:
        js = client.jetstream(timeout=3)
        retained, pending, ack_pending = [], [], []
        for stream in ('BOOKSTACK_PAGES', 'PLATFORM_EVENTS', 'CNA_DLQ'):
            info = await js.stream_info(stream)
            retained.append(([stream], info.state.messages))
            offset = 0
            while info.state.consumer_count:
                consumers = await js.consumers_info(stream, offset=offset)
                for consumer in consumers:
                    dimensions = [stream, consumer.name]
                    pending.append((dimensions, consumer.num_pending))
                    ack_pending.append((dimensions, consumer.num_ack_pending))
                if len(consumers) < 256:
                    break
                offset += len(consumers)
        return [gauge('cna_nats_stream_messages', 'Mensajes retenidos, NO backlog del consumidor', ['stream'], retained),
                gauge('cna_nats_consumer_pending', 'Mensajes aun no entregados', ['stream', 'consumer'], pending),
                gauge('cna_nats_consumer_ack_pending', 'Entregados sin ACK', ['stream', 'consumer'], ack_pending)]
    finally:
        await client.close()


def queues():
    metrics = asyncio.run(nats_metrics())
    client = redis.Redis(host=os.getenv('REDIS_HOST', 'export_redis'),
                         password=Path('/run/secrets/redis_password').read_text().strip(),
                         decode_responses=True, socket_connect_timeout=2, socket_timeout=3)
    try:
        for stream in ('export:jobs', 'export:outbox'):
            metrics += redis_metrics(stream, client.xinfo_groups(stream))
    finally:
        client.close()
    return metrics


def add_worker_labels(text, worker):
    result = []
    for family in text_string_to_metric_families(text):
        metric = Metric(family.name, family.documentation, family.type)
        for sample in family.samples:
            metric.add_sample(sample.name, dict(sample.labels, worker=worker), sample.value)
        result.append(metric)
    return result


def worker_metrics():
    addresses = sorted({row[4][0] for row in socket.getaddrinfo(
        'tasks.cna_export_worker', 8000, type=socket.SOCK_STREAM)})
    if not addresses:
        raise RuntimeError('No hay workers resolubles')
    families = {}
    opener = build_opener(ProxyHandler({}))
    for address in addresses:
        with opener.open('http://' + address + ':8000/metrics', timeout=3) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError('Limite de respuesta excedido')
        for metric in add_worker_labels(raw.decode(), address):
            if metric.name not in families:
                families[metric.name] = metric
            else:
                families[metric.name].samples.extend(metric.samples)
    return list(families.values())


def encode(metrics):
    class Snapshot:
        def collect(self):
            return iter(metrics)
    registry = CollectorRegistry()
    registry.register(Snapshot())
    return generate_latest(registry)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, error_type = 200, None
        try:
            if self.path == '/healthz':
                body, kind = b'{"status":"ok","service":"c3-collector"}', 'application/json'
            elif self.path in ('/metrics', '/worker-metrics'):
                metrics = queues() if self.path == '/metrics' else worker_metrics()
                body, kind = encode(metrics), 'text/plain; version=0.0.4; charset=utf-8'
            else:
                status, body, kind = 404, b'{"error":"not_found"}', 'application/json'
        except Exception as exc:
            status, error_type = 503, type(exc).__name__
            body, kind = b'{"error":"collection_failed"}', 'application/json'
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        print(json.dumps({'timestamp': datetime.now(timezone.utc).isoformat(),
                          'level': 'error' if status == 503 else 'info', 'service': 'c3-collector',
                          'request_id': '-', 'message': 'scrape', 'path': self.path,
                          'status': status, 'error_type': error_type}), flush=True)

    def log_message(self, *_):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 8000), Handler).serve_forever()
