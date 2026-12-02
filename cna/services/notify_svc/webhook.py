import asyncio
import hashlib
import hmac
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass

import httpx
from cryptography.fernet import InvalidToken

TIMEOUT = 3


def signature(secret: bytes, timestamp: str, body: bytes) -> str:
    message = timestamp.encode("ascii") + b"." + body
    return "sha256=" + hmac.new(secret, message, hashlib.sha256).hexdigest()


def public_address(value):
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast and not address.is_reserved


@dataclass(frozen=True)
class Outcome:
    result: str
    status: int | None = None
    retryable: bool = False


async def send(job, cipher, allow_private):
    try:
        secret = cipher.decrypt(job["secret_ciphertext"])
    except InvalidToken:
        return Outcome("invalid_secret")
    try:
        async with asyncio.timeout(TIMEOUT):
            url = httpx.URL(job["target_url"])
            addresses = await asyncio.get_running_loop().getaddrinfo(
                url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            if not addresses:
                return Outcome("connection_error", retryable=True)
            if not allow_private and not all(public_address(row[4][0]) for row in addresses):
                return Outcome("blocked_destination")
            timestamp = str(int(time.time()))
            headers = {
                "Host": url.netloc.decode("ascii"),
                "Content-Type": "application/json",
                "X-Event-Id": str(job["event_id"]),
                "X-Timestamp": timestamp,
                "X-Signature": signature(secret, timestamp, job["body"]),
            }
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
                # Dial the validated address. Preserve the original HTTP authority and TLS hostname.
                for index, entry in enumerate(addresses):
                    pinned = url.copy_with(host=entry[4][0])
                    try:
                        async with client.stream(
                            "POST", pinned, content=job["body"], headers=headers,
                            extensions={"sni_hostname": url.raw_host.decode("ascii")},
                        ) as response:
                            status = response.status_code
                        break
                    except httpx.ConnectError as error:
                        if isinstance(getattr(error.__cause__, "__cause__", None), ssl.SSLCertVerificationError):
                            return Outcome("invalid_certificate")
                        if index + 1 == len(addresses):
                            return Outcome("connection_error", retryable=True)
    except (TimeoutError, httpx.TimeoutException):
        return Outcome("timeout", retryable=True)
    except (OSError, httpx.NetworkError, httpx.RemoteProtocolError):
        return Outcome("connection_error", retryable=True)
    except (httpx.InvalidURL, httpx.UnsupportedProtocol, httpx.LocalProtocolError):
        return Outcome("invalid_destination")
    if 200 <= status < 300:
        return Outcome("delivered", status)
    return Outcome("http_error", status, status == 429 or 500 <= status < 600)
