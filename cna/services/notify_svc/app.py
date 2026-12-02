import asyncio
import ipaddress
import secrets
import socket
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.concurrency import run_in_threadpool

from .config import Settings
from .runtime import NotifyRuntime
from .store import SubscriptionStore
from .webhook import public_address

EventType = Literal["bookstack.page.created", "bookstack.page.updated", "bookstack.page.deleted"]


class SubscriptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_url: HttpUrl
    events: Annotated[list[EventType], Field(min_length=1, max_length=3)]

    @field_validator("target_url")
    @classmethod
    def validate_url(cls, url):
        if url.username is not None or url.password is not None or url.fragment is not None:
            raise ValueError("URL credentials and fragments are forbidden")
        return url

    @field_validator("events")
    @classmethod
    def validate_events(cls, events):
        if len(set(events)) != len(events):
            raise ValueError("Event types must be unique")
        return events


class SubscriptionCreated(BaseModel):
    id: UUID
    secret: str


class SubscriptionView(SubscriptionInput):
    id: UUID


class DeliveryView(BaseModel):
    event_id: UUID
    state: Literal["pending", "in_flight", "delivered", "failed", "cancelled"]
    attempts: Annotated[int, Field(ge=0, le=5)]
    last_http_status: Annotated[int, Field(ge=100, le=599)] | None


class ErrorResponse(BaseModel):
    detail: str


def validate_destination(url: HttpUrl, allow_private: bool):
    host = url.host.strip("[]").rstrip(".").lower()
    if "%" in host:
        raise HTTPException(422, "Invalid destination")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if any(not label or len(label) > 63 or not label.isascii()
               or not label.replace("-", "").isalnum()
               or label.startswith("-") or label.endswith("-") for label in labels):
            raise HTTPException(422, "Invalid destination") from None
        if not allow_private and (len(labels) < 2 or host.endswith(".localhost")):
            raise HTTPException(422, "Destination must be public")
    if allow_private:
        return
    try:
        addresses = socket.getaddrinfo(host, url.port, type=socket.SOCK_STREAM)
    except OSError:
        raise HTTPException(422, "Destination could not be resolved") from None
    if not addresses or any(
        not public_address(entry[4][0])
        for entry in addresses
    ):
        raise HTTPException(422, "Destination must be public")


def create_app(settings=None, store=None):
    settings = settings if settings is not None else Settings.from_env()
    store = store if store is not None else SubscriptionStore(settings.database_url)
    cipher = Fernet(settings.encryption_key.encode("ascii"))

    runtime = NotifyRuntime(settings, store, cipher)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            await run_in_threadpool(store.initialize)
        except psycopg.Error:
            raise RuntimeError("Subscription storage initialization failed") from None
        async with asyncio.TaskGroup() as tasks:
            background = tasks.create_task(runtime.run())
            try:
                yield
            finally:
                background.cancel()
                with suppress(asyncio.CancelledError):
                    await background

    app = FastAPI(title="notify-svc", version="0.2.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_request, _error):
        return JSONResponse({"detail": "Invalid subscription input"}, status_code=422)

    @app.exception_handler(psycopg.Error)
    async def database_error(_request, _error):
        return JSONResponse({"detail": "Subscription storage unavailable"}, status_code=503)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz", responses={503: {"model": ErrorResponse}})
    def readiness():
        store.ready()
        if settings.nats_url and not runtime.broker_ready.is_set():
            raise HTTPException(503, "Broker unavailable")
        return {"status": "ready"}

    @app.post(
        "/v2/subscriptions", status_code=201, response_model=SubscriptionCreated,
        responses={
            201: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
            422: {"model": ErrorResponse, "description": "Invalid input or destination"},
            503: {"model": ErrorResponse, "description": "Storage unavailable"},
        },
    )
    def create_subscription(data: SubscriptionInput, response: Response):
        validate_destination(data.target_url, settings.allow_private_targets)
        secret = secrets.token_urlsafe(32)
        subscription_id = store.create(
            str(data.target_url), data.events, cipher.encrypt(secret.encode("ascii"))
        )
        response.headers["Cache-Control"] = "no-store"
        return SubscriptionCreated(id=subscription_id, secret=secret)

    @app.get(
        "/v2/subscriptions", response_model=list[SubscriptionView],
        responses={503: {"model": ErrorResponse, "description": "Storage unavailable"}},
    )
    def list_subscriptions():
        return [SubscriptionView(**row) for row in store.list_active()]

    @app.delete(
        "/v2/subscriptions/{id}", status_code=204,
        responses={
            404: {"model": ErrorResponse, "description": "Subscription not found"},
            422: {"model": ErrorResponse, "description": "Invalid subscription ID"},
            503: {"model": ErrorResponse, "description": "Storage unavailable"},
        },
    )
    def delete_subscription(id: UUID):
        if not store.disable(id):
            raise HTTPException(404, "Subscription not found")
        return Response(status_code=204)

    @app.get(
        "/v2/subscriptions/{id}/deliveries", response_model=list[DeliveryView],
        responses={
            404: {"model": ErrorResponse, "description": "Subscription not found"},
            422: {"model": ErrorResponse, "description": "Invalid subscription ID"},
            503: {"model": ErrorResponse, "description": "Storage unavailable"},
        },
    )
    def list_deliveries(id: UUID):
        history = store.history(id)
        if history is None:
            raise HTTPException(404, "Subscription not found")
        return history

    @app.get("/metrics", response_class=Response, responses={
        200: {"content": {"text/plain": {"schema": {"type": "string"}}}},
    })
    def metrics():
        return Response(generate_latest(runtime.registry), media_type=CONTENT_TYPE_LATEST)

    return app
