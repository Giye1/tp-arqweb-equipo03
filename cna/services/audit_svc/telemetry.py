"""OpenTelemetry opt-in; no payloads, URLs con query, SQL ni secretos en spans."""
import json
import os
import re
import threading
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_tracers = {}
_providers = {}
_lock = threading.Lock()
_propagator = TraceContextTextMapPropagator()


def tracer(service):
    if service in _tracers:
        return _tracers[service]
    endpoint = os.environ.get('OTEL_EXPORTER_OTLP_TRACES_ENDPOINT', '')
    if not endpoint:
        return trace.NoOpTracer()
    with _lock:
        if service not in _tracers:
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            from opentelemetry.sdk.trace.sampling import ParentBased, ALWAYS_ON
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            provider = TracerProvider(resource=Resource.create({'service.name': service}),
                                      sampler=ParentBased(ALWAYS_ON))
            exporter = OTLPSpanExporter(endpoint=endpoint, timeout=2)
            provider.add_span_processor(BatchSpanProcessor(exporter, max_queue_size=256,
                max_export_batch_size=64, schedule_delay_millis=500, export_timeout_millis=3000))
            _providers[service] = provider
            _tracers[service] = provider.get_tracer('bookstack-cna', '1.1.0')
        return _tracers[service]


def carrier():
    result = {}
    _propagator.inject(result)
    return result


def log_fields():
    context = trace.get_current_span().get_span_context()
    return {'trace_id': format(context.trace_id, '032x'), 'span_id': format(context.span_id, '016x')} if context.is_valid else {}


def headers(message):
    source = getattr(message, 'headers', None) or {}
    return {key: source[key] for key in ('traceparent', 'tracestate') if isinstance(source.get(key), str)}


def event_attributes(message):
    try:
        event = json.loads(message.data)
        result = {}
        if isinstance(event.get('request_id'), str) and re.fullmatch(r'[A-Za-z0-9._-]{1,128}', event['request_id']):
            result['request_id'] = event['request_id']
        if isinstance(event.get('event_id'), str) and re.fullmatch(r'[a-fA-F0-9-]{36}', event['event_id']):
            result['messaging.message.id'] = event['event_id']
        return result
    except (ValueError, TypeError, AttributeError):
        return {}


@contextmanager
def operation(service, name, attributes=None, remote=None, kind=SpanKind.INTERNAL):
    context = None
    if remote is not None:
        safe = {key: remote[key] for key in ('traceparent', 'tracestate') if isinstance(remote.get(key), str)}
        context = _propagator.extract(safe, context=Context())
    with tracer(service).start_as_current_span(name, context=context, kind=kind,
            attributes=attributes or {}, record_exception=False, set_status_on_exception=False) as span:
        try:
            yield span
        except BaseException as exc:
            # No serializar str(exc), que podría incluir DSN, credenciales o contenido.
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            span.add_event('operation.failed', {'exception.type': type(exc).__name__})
            raise
