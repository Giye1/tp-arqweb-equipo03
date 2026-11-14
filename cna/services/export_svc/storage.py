import boto3
from botocore.config import Config
from datetime import datetime, timedelta, timezone


class Storage:
    def __init__(self, settings):
        self.settings=settings
        args=dict(aws_access_key_id=settings.s3_access_key,aws_secret_access_key=settings.s3_secret_key,
                  region_name='us-east-1',config=Config(signature_version='s3v4',
                  s3={'addressing_style':'path'},connect_timeout=3,read_timeout=10,
                  retries={'max_attempts':1}))
        self.client=boto3.client('s3',endpoint_url=settings.s3_endpoint,**args)
        # Solo genera firmas: no se conecta al gateway. Se conserva la misma
        # ruta /exports/objeto en gateway y MinIO para no invalidar SigV4.
        self.signer=boto3.client('s3',endpoint_url=settings.s3_public,**args)

    def ping(self):
        self.client.head_bucket(Bucket=self.settings.s3_bucket)

    def put(self, job, data):
        extension='pdf' if job['format']=='pdf' else 'md'
        content_type='application/pdf' if extension=='pdf' else 'text/markdown'
        key=job['job_id']+'.'+extension
        self.client.put_object(Bucket=self.settings.s3_bucket,Key=key,Body=data,ContentType=content_type,
                               Metadata={'request-id':job['request_id']})
        at=datetime.now(timezone.utc)
        url=self.signer.generate_presigned_url('get_object',Params={'Bucket':self.settings.s3_bucket,'Key':key},
                                               ExpiresIn=self.settings.url_ttl)
        return dict(object_key=key,url=url,expires_at=(at+timedelta(seconds=self.settings.url_ttl)).isoformat(),
                    content_type=content_type,size_bytes=len(data))
