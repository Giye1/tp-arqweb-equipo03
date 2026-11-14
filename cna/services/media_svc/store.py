import hashlib
import hmac
import json
from datetime import datetime,timezone
from uuid import UUID,uuid5
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from .images import InvalidMedia,MAX_BYTES


def public(record,origin='https://api.bookstack.local'):
    result={key:record[key] for key in ('media_id','filename','content_type','size_bytes','width','height','created_at')}
    base=origin+'/v2/media/'+record['media_id']
    result['url']=base+'/content'
    result['thumbnail']=dict(url=base+'/thumbnail',width=record['thumb_width'],height=record['thumb_height'])
    return result


def conflict(exc):
    return str(exc.response.get('Error',{}).get('Code')) in ('PreconditionFailed','ConditionalRequestConflict','412','409')


class Store:
    def __init__(self,settings,client=None):
        self.settings=settings
        self.client=client or boto3.client('s3',endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,aws_secret_access_key=settings.s3_secret_key,
            region_name='us-east-1',config=Config(signature_version='s3v4',s3={'addressing_style':'path'},
            connect_timeout=3,read_timeout=10,retries={'max_attempts':1}))

    def ping(self):
        self.client.head_bucket(Bucket=self.settings.s3_bucket)

    def read(self,media_id):
        try:
            obj=self.client.get_object(Bucket=self.settings.s3_bucket,Key='records/'+media_id+'.json')
        except ClientError as exc:
            if str(exc.response.get('Error',{}).get('Code')) in ('NoSuchKey','404'):
                return None,None
            raise
        try:
            record=json.loads(obj['Body'].read(16384))
        finally:
            obj['Body'].close()
        return record,obj['ETag']

    def write(self,record,**condition):
        return self.client.put_object(Bucket=self.settings.s3_bucket,Key='records/'+record['media_id']+'.json',
            Body=json.dumps(record,sort_keys=True).encode(),ContentType='application/json',**condition)

    def upload(self,data,info,filename,page_id,key,request_id):
        digest=hashlib.sha256(data).hexdigest()
        fingerprint=json.dumps([digest,filename,page_id,info['content_type']])
        identity=hmac.new(self.settings.api_key.encode(),key.encode(),hashlib.sha256).hexdigest()
        media_id=str(UUID(identity[:32],version=5))
        record,etag=self.read(media_id)
        if record is None:
            base='content/'+media_id+'/'
            payload=dict(media_id=media_id,object_key=base+'original.'+info['extension'],
                thumbnail_key=base+'thumbnail.png',content_type=info['content_type'],size_bytes=len(data),
                actor={'id':None,'name':'Servicio de medios CNA'})
            if page_id is not None:
                payload['page_id']=page_id
            record=dict(media_id=media_id,filename=filename,content_type=info['content_type'],size_bytes=len(data),
                width=info['width'],height=info['height'],thumb_width=info['thumb_width'],thumb_height=info['thumb_height'],
                created_at=datetime.now(timezone.utc).isoformat(),fingerprint=fingerprint,
                object_key=payload['object_key'],thumbnail_key=payload['thumbnail_key'],status='uploading',published=False,
                event=dict(event_id=str(uuid5(UUID(media_id),'media.uploaded')),type='media.uploaded',version='1.0',
                    occurred_at=datetime.now(timezone.utc).isoformat(),request_id=request_id,payload=payload))
            try:
                result=self.write(record,IfNoneMatch='*')
                etag=result['ETag']
            except ClientError as exc:
                if not conflict(exc): raise
                record,etag=self.read(media_id)
                if record is None: raise RuntimeError('Reserva concurrente no visible') from None
        if record['fingerprint']!=fingerprint:
            raise InvalidMedia(409,'idempotency_conflict')
        if record['status']=='ready':
            return public(record,getattr(self.settings,'public_url','https://api.bookstack.local'))
        # Reintentar la misma clave recupera una subida interrumpida. Las claves
        # de objetos y del evento son estables. El registro ready es el commit.
        self.client.put_object(Bucket=self.settings.s3_bucket,Key=record['object_key'],Body=data,
                               ContentType=info['content_type'])
        self.client.put_object(Bucket=self.settings.s3_bucket,Key=record['thumbnail_key'],Body=info['thumbnail'],
                               ContentType='image/png')
        record=dict(record,status='ready')
        try:
            self.write(record,IfMatch=etag)
        except ClientError as exc:
            if not conflict(exc): raise
            record,_=self.read(media_id)
            if not record or record['status']!='ready' or record['fingerprint']!=fingerprint:
                raise RuntimeError('Commit concurrente incompleto') from None
        return public(record,getattr(self.settings,'public_url','https://api.bookstack.local'))

    def get(self,media_id):
        record,_=self.read(media_id)
        return record if record and record['status']=='ready' else None

    def binary(self,record,thumbnail=False):
        obj=self.client.get_object(Bucket=self.settings.s3_bucket,
            Key=record['thumbnail_key'] if thumbnail else record['object_key'])
        try:
            data=obj['Body'].read(MAX_BYTES+1)
        finally:
            obj['Body'].close()
        if len(data)>MAX_BYTES: raise RuntimeError('Objeto fuera de limite')
        return data

    def pending(self):
        paginator=self.client.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=self.settings.s3_bucket,Prefix='records/'):
            for item in page.get('Contents',[]):
                media_id=item['Key'].removeprefix('records/').removesuffix('.json')
                record,etag=self.read(media_id)
                if record and record['status']=='ready' and not record['published']:
                    yield record,etag

    def sent(self,record,etag):
        try:
            self.write(dict(record,published=True),IfMatch=etag)
        except ClientError as exc:
            if not conflict(exc): raise

