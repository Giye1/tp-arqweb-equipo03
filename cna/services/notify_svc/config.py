import os
from pathlib import Path
from dataclasses import dataclass, field

from psycopg.conninfo import make_conninfo


def configured_secret(name):
    filename = os.getenv(name + "_FILE")
    return Path(filename).read_text().strip() if filename else os.getenv(name)


def configured_database():
    if "NOTIFY_DATABASE_URL" in os.environ:
        return os.environ["NOTIFY_DATABASE_URL"]
    return make_conninfo(
        host=os.environ["PGHOST"], dbname=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"], password=configured_secret("NOTIFY_DB_PASSWORD"),
    )


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    encryption_key: str = field(repr=False)
    allow_private_targets: bool = False

    nats_url: str | None = field(default=None, repr=False)
    workers: int = 8
    nats_token: str | None = field(default=None, repr=False)
    contract_dir: Path = Path(__file__).resolve().parents[2] / "contracts"

    def __post_init__(self):
        if not 2 <= self.workers <= 32:
            raise ValueError("NOTIFY_WORKERS must be between 2 and 32")

    @classmethod
    def from_env(cls):
        return cls(
            database_url=configured_database(),
            encryption_key=configured_secret("NOTIFY_ENCRYPTION_KEY") or "",
            allow_private_targets=os.getenv("NOTIFY_ALLOW_PRIVATE_TARGETS") == "1",
            nats_url=os.getenv("NOTIFY_NATS_URL", "nats://nats:4222"),
            nats_token=configured_secret("NOTIFY_NATS_TOKEN"),
            workers=int(os.getenv("NOTIFY_WORKERS", "8")),
            contract_dir=Path(os.getenv("CONTRACT_DIR", str(cls.contract_dir))),
        )
