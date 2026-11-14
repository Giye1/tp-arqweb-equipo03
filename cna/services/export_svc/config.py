from pathlib import Path
from audit_svc.config import value


class Settings:
    def __init__(self):
        self.api_key=value('SERVICE_API_KEY')
        self.role=value('EXPORT_ROLE','api')
        if self.role not in ('api','worker'):
            raise ValueError('EXPORT_ROLE invalido')
        self.redis_host=value('REDIS_HOST','export_redis')
        self.redis_port=int(value('REDIS_PORT','6379'))
        self.redis_password=value('REDIS_PASSWORD')
        self.nats_url=value('NATS_URL','nats://nats:4222')
        self.nats_token=value('NATS_TOKEN')
        self.contract_dir=Path(value('CONTRACT_DIR','/app/contracts'))
        self.bookstack_url=value('BOOKSTACK_URL','https://bookstack.local').rstrip('/')
        self.bookstack_token=value('BOOKSTACK_TOKEN')
        self.bookstack_ca=Path(value('BOOKSTACK_CA_FILE'))
        self.api_timeout=float(value('BOOKSTACK_TIMEOUT','20'))
        self.max_export_bytes=int(value('MAX_EXPORT_BYTES','16777216'))
        self.s3_endpoint=value('S3_ENDPOINT','http://minio:9000')
        self.s3_public=value('S3_PUBLIC_URL','https://api.bookstack.local').rstrip('/')
        self.s3_access_key=value('S3_ACCESS_KEY')
        self.s3_secret_key=value('S3_SECRET_KEY')
        self.s3_bucket=value('S3_BUCKET','exports')
        self.url_ttl=int(value('EXPORT_URL_TTL','60'))
        self.lease_ms=int(value('EXPORT_LEASE_MS','120000'))
        if not 5 <= self.url_ttl <= 3600 or self.lease_ms < 120000:
            raise ValueError('TTL o reserva invalida')
        if self.s3_public != 'https://api.bookstack.local':
            raise ValueError('La URL publica debe pasar por el gateway')
