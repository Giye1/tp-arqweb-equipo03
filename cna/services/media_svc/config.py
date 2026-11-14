from pathlib import Path
from audit_svc.config import value


class Settings:
    def __init__(self):
        self.api_key=value('SERVICE_API_KEY')
        self.public_url=value('PUBLIC_URL','https://api.bookstack.local').rstrip('/')
        self.s3_endpoint=value('S3_ENDPOINT','http://minio:9000')
        self.s3_bucket=value('S3_BUCKET','media')
        self.s3_access_key=value('S3_ACCESS_KEY')
        self.s3_secret_key=value('S3_SECRET_KEY')
        self.nats_url=value('NATS_URL','nats://nats:4222')
        self.nats_token=value('NATS_TOKEN')
        self.contract_dir=Path(value('CONTRACT_DIR','/app/contracts'))
        self.bookstack_url=value('BOOKSTACK_URL','https://bookstack.local').rstrip('/')
        self.bookstack_token=value('BOOKSTACK_TOKEN')
        self.bookstack_ca=Path(value('BOOKSTACK_CA_FILE'))

