"""Redact test credentials before diagnostics are printed or persisted."""
import os
import re
import sys

VALUES = set()
SENSITIVE_NAME = re.compile(r"secret|token|password|credential|api.key|encryption.key|database.url", re.I)
FIELD = re.compile(
    r"""(?ix)
    (?P<key> ['"]? (?:authorization|proxy-authorization|password|passwd|secret|
        [\w-]*(?:_TOKEN|_PASSWORD|_SECRET|_CREDENTIALS|_API_KEY|_ENCRYPTION_KEY)|
        token|api[_-]?key|x-signature) ['"]? \s* [:=] \s*)
    (?: '[^'\r\n]*' | "[^"\r\n]*" | (?:bearer|basic|token)\s+[^\s,;]+ |
        [^\s,'";}\]]+)
    """
)
USERINFO = re.compile(r"(?i)([a-z][\w+.-]*://)[^\s/@]+@")
XML_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
SIGNATURE = re.compile(r"(?i)sha256=[0-9a-f]{64}")


def register(value):
    if isinstance(value, str) and value:
        VALUES.add(value)


def redact(text):
    environment = [value for name, value in os.environ.items() if SENSITIVE_NAME.search(name)]
    for value in sorted(set(environment) | VALUES, key=len, reverse=True):
        if len(value) >= 4:
            text = text.replace(value, "[REDACTED]")
    text = FIELD.sub(r"\g<key>[REDACTED]", text)
    text = USERINFO.sub(r"\1[REDACTED]@", text)
    return XML_CONTROL.sub("\ufffd", SIGNATURE.sub("[REDACTED]", text))


if __name__ == "__main__":
    for line in sys.stdin:
        sys.stdout.write(redact(line))
