"""Small in-process protections for a single-instance portfolio deployment."""

from base64 import b64decode
from collections import deque
from secrets import compare_digest
from time import monotonic


def validate_access_password(environment, password):
    if environment.lower() == "production" and len(password) < 16:
        raise RuntimeError("Production mode requires WEB_ACCESS_PASSWORD with at least 16 characters.")


def valid_basic_auth(header, password):
    if not header or not password:
        return False
    scheme, separator, encoded = header.partition(" ")
    if not separator or scheme.lower() != "basic":
        return False
    try:
        credentials = b64decode(encoded, validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    _, separator, supplied_password = credentials.partition(":")
    return bool(separator) and compare_digest(supplied_password.encode("utf-8"), password.encode("utf-8"))


class SlidingWindowLimiter:
    def __init__(self, limit, window_seconds, max_clients=4096):
        if limit < 1 or window_seconds <= 0 or max_clients < 1:
            raise ValueError("Rate limit, window, and client capacity must be positive.")
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self.requests = {}

    def allow(self, key, now=None):
        current = monotonic() if now is None else now
        threshold = current - self.window_seconds
        bucket = self.requests.get(key)
        if bucket is not None:
            while bucket and bucket[0] <= threshold:
                bucket.popleft()
        if bucket is None and len(self.requests) >= self.max_clients:
            for old_key, old_bucket in list(self.requests.items()):
                while old_bucket and old_bucket[0] <= threshold:
                    old_bucket.popleft()
                if not old_bucket:
                    del self.requests[old_key]
            if len(self.requests) >= self.max_clients:
                return False
        if bucket is None:
            bucket = self.requests[key] = deque()
        if len(bucket) >= self.limit:
            return False
        bucket.append(current)
        return True
