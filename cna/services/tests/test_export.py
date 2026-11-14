import asyncio
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,AsyncMock
from uuid import uuid4
from urllib.error import HTTPError
import jsonschema
import yaml
from fastapi.testclient import TestClient
from export_svc.app import create_app,parse_request
from export_svc.store import event,public
from export_svc.source import Source,SourceError
from export_svc.runtime import process
from audit_svc.events import Events

CONTRACTS=Path(os.environ.get('CONTRACT_DIR',Path(__file__).resolve().parents[2]/'contracts'))
JOB=dict(job_id=str(uuid4()),state='queued',created_at='2026-11-14T01:00:00Z',
    updated_at='2026-11-14T01:00:00Z',format='pdf',request_id='export-test',
    source={'type':'page','id':3},fingerprint='internal',attempts=1)
FILE=dict(object_key=JOB['job_id']+'.pdf',url='https://api.bookstack.local/exports/'+JOB['job_id']+'.pdf?X-Amz-Expires=60',
    expires_at='2026-11-14T01:01:00Z',content_type='application/pdf',size_bytes=100)


def validate(value,name):
    contract=yaml.safe_load((CONTRACTS/'export-svc.openapi.yaml').read_text(encoding='utf-8'))
    schema={'components':contract['components'],'$ref':'#/components/schemas/'+name}
    jsonschema.Draft202012Validator(schema,format_checker=jsonschema.FormatChecker()).validate(value)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.store=Mock()
        self.store.create.return_value=dict(JOB)
        self.store.get.return_value=dict(JOB)
        self.runtime=SimpleNamespace(ping=AsyncMock())
        self.client=TestClient(create_app(SimpleNamespace(api_key='test-only',role='api'),
            self.store,Mock(),Mock(),self.runtime))
        self.headers={'X-API-Key':'test-only','X-Request-ID':'export-test','Idempotency-Key':'page3-pdf-001'}

    def test_post_202_matches_contract_and_propagates_request(self):
        response=self.client.post('/v2/exports',headers=self.headers,json={'page_id':3,'format':'pdf'})
        self.assertEqual(response.status_code,202)
        validate(response.json(),'JobQueued')
        self.assertEqual(response.headers['X-Request-ID'],'export-test')
        self.store.create.assert_called_once_with({'type':'page','id':3},'pdf','export-test','page3-pdf-001')
        self.assertNotIn('fingerprint',response.json())

    def test_auth_required(self):
        response=self.client.post('/v2/exports',json={'page_id':3,'format':'pdf'})
        self.assertEqual(response.status_code,401)
        self.store.create.assert_not_called()

    def test_invalid_requests_are_400_before_queue(self):
        for body in ({'page_id':True,'format':'pdf'},{'page_id':0,'format':'pdf'},
            {'page_id':3,'book_id':2,'format':'pdf'},{'format':'pdf'},
            {'page_id':3,'format':'exe'},{'page_id':3,'format':'pdf','url':'http://bad/'},[]):
            with self.subTest(body=body):
                self.assertEqual(self.client.post('/v2/exports',headers=self.headers,json=body).status_code,400)
        self.store.create.assert_not_called()

    def test_idempotency_key_required_and_conflict_rejected(self):
        headers=dict(self.headers)
        del headers['Idempotency-Key']
        self.assertEqual(self.client.post('/v2/exports',headers=headers,json={'page_id':3,'format':'pdf'}).status_code,400)
        self.store.create.side_effect=ValueError('conflict')
        self.assertEqual(self.client.post('/v2/exports',headers=self.headers,json={'page_id':3,'format':'pdf'}).status_code,400)

    def test_all_get_states_match_openapi(self):
        for state in ('queued','running','done','failed'):
            self.store.get.return_value=dict(JOB,state=state,file=FILE,
                failure={'code':'source_unavailable','message':'No disponible'})
            response=self.client.get('/v2/exports/'+JOB['job_id'],headers=self.headers)
            self.assertEqual(response.status_code,200)
            validate(response.json(),'ExportJob')
            self.assertNotIn('object_key',json.dumps(response.json()))

    def test_missing_job_is_404_and_malformed_id_400(self):
        self.store.get.return_value=None
        self.assertEqual(self.client.get('/v2/exports/'+JOB['job_id'],headers=self.headers).status_code,404)
        self.assertEqual(self.client.get('/v2/exports/not-a-uuid',headers=self.headers).status_code,400)

    def test_liveness_readiness_and_prometheus(self):
        self.assertEqual(self.client.get('/healthz').status_code,200)
        self.runtime.ping.side_effect=RuntimeError('dependency unavailable')
        self.assertEqual(self.client.get('/readyz').status_code,503)
        metrics=self.client.get('/metrics').text
        self.assertIn('http_requests_total{code="503"}',metrics)
        self.assertIn('http_request_duration_seconds_bucket',metrics)

    def test_queue_failure_returns_uniform_503(self):
        self.store.create.side_effect=RuntimeError('backend secret must never be echoed')
        response=self.client.post('/v2/exports',headers=self.headers,json={'page_id':3,'format':'pdf'})
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.json()['error']['request_id'],'export-test')
        self.assertNotIn('backend secret',response.text)

    def test_worker_does_not_expose_job_submission(self):
        client=TestClient(create_app(SimpleNamespace(api_key='test-only',role='worker'),Mock(),Mock(),Mock(),self.runtime))
        self.assertEqual(client.post('/v2/exports',headers=self.headers,json={'page_id':3,'format':'pdf'}).status_code,404)


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_then_upload_then_commit(self):
        order=[]
        store,source,storage,log=Mock(),Mock(),Mock(),Mock()
        store.start.return_value=dict(JOB)
        source.fetch.side_effect=lambda job: (order.append('native-api') or b'%PDF-test')
        storage.put.side_effect=lambda job,data: (order.append('minio') or FILE)
        store.finish.side_effect=lambda *a: (order.append('commit') or True)
        self.assertEqual(await process(store,source,storage,'1-0',JOB['job_id'],log),'done')
        self.assertEqual(order,['native-api','minio','commit'])
        source.fetch.assert_called_once_with(JOB)
        store.finish.assert_called_once()
        self.assertEqual(store.finish.call_args.args[3],FILE)
        store.ack_job.assert_not_called()

    async def test_forbidden_source_marks_failed_without_upload(self):
        store,source,storage=Mock(),Mock(),Mock()
        store.start.return_value=dict(JOB)
        source.fetch.side_effect=SourceError('source_forbidden')
        self.assertEqual(await process(store,source,storage,'1-0',JOB['job_id'],Mock()),'failed')
        storage.put.assert_not_called()
        self.assertEqual(store.finish.call_args.args[4]['code'],'source_forbidden')

    async def test_already_terminal_job_is_not_exported_again(self):
        store,source,storage=Mock(),Mock(),Mock()
        store.start.return_value=None
        self.assertEqual(await process(store,source,storage,'1-0',JOB['job_id'],Mock()),'already_terminal')
        source.fetch.assert_not_called()
        store.ack_job.assert_called_once_with('1-0')

    async def test_worker_cancel_leaves_job_unacknowledged_for_recovery(self):
        store,source,storage=Mock(),Mock(),Mock()
        store.start.return_value=dict(JOB)
        source.fetch.side_effect=asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await process(store,source,storage,'1-0',JOB['job_id'],Mock())
        store.finish.assert_not_called()
        store.ack_job.assert_not_called()


class SourceAndEventTests(unittest.TestCase):
    def setUp(self):
        self.source=object.__new__(Source)
        self.source.settings=SimpleNamespace(bookstack_url='https://bookstack.local',bookstack_token='test-only',
            api_timeout=20,max_export_bytes=100)
        self.source.opener=Mock()

    def test_native_export_url_and_request_id(self):
        from unittest.mock import MagicMock
        response=MagicMock()
        response.read.return_value=b'%PDF-test'
        response.headers.get_content_type.return_value='application/pdf'
        self.source.opener.open.return_value=MagicMock()
        self.source.opener.open.return_value.__enter__.return_value=response
        self.assertEqual(self.source.fetch(JOB),b'%PDF-test')
        request=self.source.opener.open.call_args.args[0]
        self.assertEqual(request.full_url,'https://bookstack.local/api/pages/3/export/pdf')
        self.assertEqual(request.get_header('X-request-id'),'export-test')

    def test_forbidden_does_not_echo_server_details(self):
        self.source.opener.open.side_effect=HTTPError('https://bookstack.local',403,'private server body',{},None)
        with self.assertRaises(SourceError) as ctx:
            self.source.fetch(JOB)
        self.assertEqual(str(ctx.exception),'source_forbidden')
        self.assertFalse(ctx.exception.retry)

    def test_events_match_asyncapi_and_keep_request_id(self):
        validator=Events(CONTRACTS)
        for kind,result in (('export.requested',None),('export.completed',FILE)):
            emitted=event(kind,JOB,result)
            validator.validate(emitted)
            self.assertEqual(emitted['request_id'],'export-test')
        self.assertEqual(public(dict(JOB,state='done',file=FILE))['file']['expires_at'],FILE['expires_at'])
