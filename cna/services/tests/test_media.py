from io import BytesIO
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,AsyncMock
from uuid import uuid4
import hashlib
from PIL import Image
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
import yaml,jsonschema
from audit_svc.events import Events
from media_svc.app import create_app
from media_svc.images import process,InvalidMedia,MAX_BYTES
from media_svc.store import Store,public

CONTRACTS=Path(os.environ.get('CONTRACT_DIR',Path(__file__).resolve().parents[2]/'contracts'))


def image_bytes(fmt='PNG',size=(640,480)):
    buffer=BytesIO(); Image.new('RGB',size,'teal').save(buffer,format=fmt); return buffer.getvalue()


def validate(result):
    contract=yaml.safe_load((CONTRACTS/'media-svc.openapi.yaml').read_text(encoding='utf-8'))
    schema={'components':contract['components'],'$ref':'#/components/schemas/Media'}
    jsonschema.Draft202012Validator(schema,format_checker=jsonschema.FormatChecker()).validate(result)


class S3Fake:
    def __init__(self): self.objects={}; self.fail_thumbnail_once=False
    def head_bucket(self,**kwargs): pass
    def put_object(self,Bucket,Key,Body,ContentType,IfMatch=None,IfNoneMatch=None):
        previous=self.objects.get(Key)
        if (IfNoneMatch=='*' and previous) or (IfMatch and (not previous or previous[2]!=IfMatch)):
            raise ClientError({'Error':{'Code':'PreconditionFailed'}},'PutObject')
        if self.fail_thumbnail_once and Key.endswith('thumbnail.png'):
            self.fail_thumbnail_once=False
            raise ClientError({'Error':{'Code':'ServiceUnavailable'}},'PutObject')
        etag='"'+hashlib.sha256(Body).hexdigest()+'"'
        self.objects[Key]=(Body,ContentType,etag); return {'ETag':etag}
    def get_object(self,Bucket,Key):
        if Key not in self.objects: raise ClientError({'Error':{'Code':'NoSuchKey'}},'GetObject')
        data,mime,etag=self.objects[Key]; return {'Body':BytesIO(data),'ETag':etag,'ContentType':mime}
    def get_paginator(self,name):
        fake=self
        class Paginator:
            def paginate(self,Bucket,Prefix):
                yield {'Contents':[{'Key':key} for key in fake.objects if key.startswith(Prefix)]}
        return Paginator()


class ImageTests(unittest.TestCase):
    def test_thumbnail_preserves_aspect_and_supported_types(self):
        for fmt,mime in (('PNG','image/png'),('JPEG','image/jpeg'),('WEBP','image/webp')):
            info=process(image_bytes(fmt),mime)
            self.assertEqual((info['width'],info['height']),(640,480))
            self.assertEqual((info['thumb_width'],info['thumb_height']),(320,240))
            with Image.open(BytesIO(info['thumbnail'])) as thumb:
                self.assertEqual(thumb.size,(320,240)); self.assertEqual(thumb.format,'PNG')
    def test_false_signature_and_svg_rejected(self):
        for data,mime in ((b'<svg/>','image/svg+xml'),(b'invalid','image/png'),(image_bytes(),'image/jpeg')):
            with self.assertRaises(InvalidMedia) as ctx: process(data,mime)
            self.assertEqual(ctx.exception.status,415)
    def test_oversized_file_rejected(self):
        with self.assertRaises(InvalidMedia) as ctx: process(b'x'*(MAX_BYTES+1),'image/png')
        self.assertEqual(ctx.exception.status,413)
    def test_dimensions_rejected_before_full_processing(self):
        with self.assertRaises(InvalidMedia) as ctx: process(image_bytes(size=(5001,4000)),'image/png')
        self.assertEqual(ctx.exception.status,413)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.settings=SimpleNamespace(api_key='media-test',s3_bucket='media')
        self.s3=S3Fake(); self.store=Store(self.settings,self.s3)
        self.data=image_bytes(); self.info=process(self.data,'image/png')
    def upload(self,key='upload-001',data=None,request='media-request'):
        data=self.data if data is None else data
        return self.store.upload(data,process(data,'image/png'),'control.png',3,key,request)
    def test_upload_metadata_and_binaries_match_contract(self):
        result=self.upload(); validate(result)
        record=self.store.get(result['media_id'])
        self.assertEqual(self.store.binary(record),self.data)
        self.assertEqual(Image.open(BytesIO(self.store.binary(record,True))).size,(320,240))
        Events(CONTRACTS).validate(record['event'])
        self.assertEqual(record['event']['request_id'],'media-request')
    def test_idempotency_persists_across_store_recreation(self):
        first=self.upload()
        self.store=Store(self.settings,self.s3)
        self.assertEqual(self.upload(request='new-request'),first)
        self.assertEqual(len(self.s3.objects),3)
        self.assertEqual(len(list(self.store.pending())),1)
    def test_same_key_different_file_is_409_without_overwrite(self):
        first=self.upload()
        with self.assertRaises(InvalidMedia) as ctx: self.upload(data=image_bytes(size=(640,481)))
        self.assertEqual(ctx.exception.status,409)
        self.assertEqual(self.store.binary(self.store.get(first['media_id'])),self.data)
    def test_interrupted_upload_can_resume_without_publishing_incomplete_record(self):
        self.s3.fail_thumbnail_once=True
        with self.assertRaises(ClientError): self.upload(request='first-request')
        self.assertEqual(list(self.store.pending()),[])
        result=self.upload(request='retry-request')
        self.assertEqual(len(self.s3.objects),3)
        self.assertEqual(self.store.get(result['media_id'])['event']['request_id'],'first-request')
    def test_outbox_sent_only_changes_publication_status(self):
        result=self.upload(); record,etag=next(self.store.pending())
        self.store.sent(record,etag)
        self.assertEqual(list(self.store.pending()),[])
        self.assertEqual(public(self.store.get(result['media_id'])),result)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.s3=S3Fake()
        self.store=Store(SimpleNamespace(api_key='test-only',s3_bucket='media'),self.s3)
        self.runtime=SimpleNamespace(ping=AsyncMock())
        self.reader=SimpleNamespace(visible=Mock(return_value=True))
        self.client=TestClient(create_app(SimpleNamespace(api_key='test-only'),self.store,self.runtime,self.reader))
        self.headers={'X-API-Key':'test-only','X-Request-ID':'media-request','Idempotency-Key':'http-image-001'}
    def upload(self,headers=None,**kwargs):
        return self.client.post('/v2/media',headers=self.headers if headers is None else headers,
            files={'file':('control.png',image_bytes(),'image/png')},**kwargs)
    def test_real_multipart_upload_then_get_thumbnail(self):
        response=self.upload(data={'page_id':'3'})
        self.assertEqual(response.status_code,200); validate(response.json())
        ident=response.json()['media_id']; self.reader.visible.assert_called_once_with(3,'media-request')
        thumb=self.client.get('/v2/media/'+ident+'/thumbnail',headers=self.headers)
        self.assertEqual(thumb.status_code,200)
        self.assertEqual(thumb.headers['content-type'],'image/png')
        self.assertEqual(Image.open(BytesIO(thumb.content)).size,(320,240))
        self.assertEqual(thumb.headers['X-Request-ID'],'media-request')
    def test_unauthorized_and_missing_idempotency(self):
        self.assertEqual(self.upload(headers={}).status_code,401)
        self.assertEqual(self.upload(headers={'X-API-Key':'test-only'}).status_code,400)
    def test_private_page_reference_denied(self):
        self.reader.visible.return_value=False
        self.assertEqual(self.upload(data={'page_id':'3'}).status_code,403)
        self.assertEqual(self.s3.objects,{})
    def test_unknown_resource_404_and_malformed_uuid_400(self):
        self.assertEqual(self.client.get('/v2/media/'+str(uuid4()),headers=self.headers).status_code,404)
        self.assertEqual(self.client.get('/v2/media/invalid',headers=self.headers).status_code,400)
    def test_content_download_is_original(self):
        result=self.upload().json()
        response=self.client.get('/v2/media/'+result['media_id']+'/content',headers=self.headers)
        self.assertEqual(response.content,image_bytes())
    def test_sondes_metrics_and_dependency_failure(self):
        self.assertEqual(self.client.get('/healthz').status_code,200)
        self.runtime.ping.side_effect=RuntimeError('dependency secret')
        response=self.client.get('/readyz'); self.assertEqual(response.status_code,503)
        self.assertNotIn('dependency secret',response.text)
        metrics=self.client.get('/metrics').text
        self.assertIn('http_requests_total{code="503"}',metrics)
        self.assertIn('http_request_duration_seconds_bucket',metrics)
