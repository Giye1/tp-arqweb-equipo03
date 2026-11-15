import asyncio
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from audit_svc import telemetry
from audit_svc.broker import handle as audit_handle
from event_bridge.publisher import publish_pending
from event_bridge.store import Store
from search_svc.broker import handle as search_handle
from search_svc.bookstack import Reader
from event_bridge.app import create_app
from fastapi.testclient import TestClient


class TelemetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.old = dict(telemetry._tracers)
        self.exporter = InMemorySpanExporter()
        self.providers = []
        for name in ('event-bridge', 'search-svc', 'audit-svc'):
            provider = TracerProvider(resource=Resource.create({'service.name': name}))
            provider.add_span_processor(SimpleSpanProcessor(self.exporter))
            telemetry._tracers[name] = provider.get_tracer('test')
            self.providers.append(provider)

    def tearDown(self):
        telemetry._tracers.clear(); telemetry._tracers.update(self.old)
        for provider in self.providers:
            provider.shutdown()

    async def test_context_survives_durable_outbox_and_both_consumers(self):
        event = {'event_id': '38213507-ee9d-4c9b-8ed8-e901cd1b62e6',
                 'type': 'bookstack.page.updated', 'version': '1.0',
                 'request_id': 'real-operation', 'occurred_at': '2026-11-15T14:00:00Z',
                 'payload': {'page_id': 3, 'book_id': 2, 'actor': {'id': 1, 'name': 'Admin'}}}
        with telemetry.operation('event-bridge', 'webhook.receive') as root:
            with telemetry.operation('event-bridge', 'bridge.inbox.transaction') as inbox:
                persisted = telemetry.carrier()['traceparent']
                store = Store(Mock())
                conn = MagicMock(); conn.__enter__.return_value = conn
                conn.execute.return_value.fetchone.return_value = {'event_id': event['event_id']}
                store.connect = Mock(return_value=conn)
                store.accept('fingerprint', event, {'event': 'page_update'}, traceparent=persisted)
                self.assertEqual(conn.execute.call_args_list[-1].args[1][2], persisted)
                inbox_id = inbox.get_span_context().span_id
            trace_id = root.get_span_context().trace_id
        self.assertFalse(trace.get_current_span().get_span_context().is_valid)
        outbox = Mock()
        outbox.claim.return_value = [{'event_id': event['event_id'], 'event': event, 'traceparent': persisted}]
        js = SimpleNamespace(publish=AsyncMock())
        await publish_pending(js, outbox)
        call = js.publish.await_args
        headers = call.kwargs['headers']
        self.assertEqual(json.loads(call.args[1]), event)  # Contrato de negocio intacto.
        self.assertEqual(headers['traceparent'].split('-')[1], format(trace_id, '032x'))
        message = SimpleNamespace(data=call.args[1], headers=headers, subject=event['type'],
                                  ack_sync=AsyncMock(), metadata=SimpleNamespace(num_delivered=1))
        events = SimpleNamespace(validate=Mock())
        await search_handle(message, SimpleNamespace(record=Mock(return_value=True)), events, js, 5)
        await audit_handle(message, SimpleNamespace(record=Mock(return_value=True)), events, js, 5)
        spans = self.exporter.get_finished_spans()
        self.assertEqual({s.context.trace_id for s in spans}, {trace_id})
        publication = next(s for s in spans if s.name == 'nats.publish')
        self.assertEqual(publication.parent.span_id, inbox_id)
        consumers = [s for s in spans if s.name == 'nats.consume']
        self.assertEqual(len(consumers), 2)
        self.assertTrue(all(s.parent.span_id == publication.context.span_id for s in consumers))
        self.assertTrue(all(s.end_time >= s.start_time for s in spans))
        self.assertTrue({'search.index.transaction', 'audit.transaction', 'nats.ack'} <= {s.name for s in spans})
        self.assertEqual(message.ack_sync.await_count, 2)

    async def test_context_propagates_into_to_thread(self):
        with telemetry.operation('search-svc', 'consumer') as parent:
            def thread_work():
                with telemetry.operation('search-svc', 'db.commit'):
                    return telemetry.log_fields()
            fields = await asyncio.to_thread(thread_work)
        self.assertEqual(fields['trace_id'], format(parent.get_span_context().trace_id, '032x'))
        spans = self.exporter.get_finished_spans()
        self.assertEqual(spans[0].parent.span_id, parent.get_span_context().span_id)

    async def test_real_http_handler_persists_context_from_its_server_span(self):
        store = Mock()
        store.accept.return_value = {'event_id': '38213507-ee9d-4c9b-8ed8-e901cd1b62e6', 'state': 'accepted'}
        settings = SimpleNamespace(api_key='unused', webhook_token='test-only',
            contract_dir=Path(os.environ.get('CONTRACT_DIR', Path(__file__).resolve().parents[2]/'contracts')),
            max_webhook_bytes=2097152)
        client = TestClient(create_app(settings, store, SimpleNamespace(ping=AsyncMock())))
        response = client.post('/internal/webhooks/bookstack?token=test-only',
            headers={'X-Request-ID': 'http-operation'}, json={'event': 'page_update',
            'triggered_at': '2026-11-15T14:00:00Z', 'triggered_by': {'id': 1, 'name': 'Admin'},
            'webhook_id': 1, 'related_item': {'id': 3, 'book_id': 2}})
        self.assertEqual(response.status_code, 202)
        persisted = store.accept.call_args.kwargs['traceparent']
        spans = self.exporter.get_finished_spans()
        server = next(s for s in spans if s.name == 'webhook.receive')
        inbox = next(s for s in spans if s.name == 'bridge.inbox.transaction')
        self.assertEqual(persisted.split('-')[1], format(server.context.trace_id, '032x'))
        self.assertEqual(persisted.split('-')[2], format(inbox.context.span_id, '016x'))
        self.assertEqual(inbox.parent.span_id, server.context.span_id)
        self.assertNotIn('test-only', str([dict(s.attributes) for s in spans]))

    async def test_client_span_does_not_capture_query_or_authorization(self):
        reader = Reader.__new__(Reader)
        reader._get = Mock(side_effect=lambda *args: telemetry.carrier())
        with telemetry.operation('search-svc', 'consumer'):
            headers = reader.get('/api/pages?token=private-value', 'request')
        span = next(s for s in self.exporter.get_finished_spans() if s.name == 'bookstack.rest.read')
        self.assertEqual(span.attributes['url.path'], '/api/pages')
        self.assertNotIn('private-value', str(dict(span.attributes)))
        self.assertIn('traceparent', headers)

    async def test_exception_details_not_recorded_and_context_resets(self):
        with self.assertRaises(RuntimeError):
            with telemetry.operation('event-bridge', 'transaction'):
                raise RuntimeError('postgres password=private-value')
        span = self.exporter.get_finished_spans()[0]
        self.assertEqual(span.status.description, 'RuntimeError')
        self.assertNotIn('private-value', str(span.events)+str(span.attributes))
        self.assertEqual(telemetry.log_fields(), {})


if __name__ == '__main__':
    unittest.main(verbosity=2)
