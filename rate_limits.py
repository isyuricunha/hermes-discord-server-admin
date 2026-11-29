
"""Process-local Discord REST admission using server-provided rate limits."""

from collections import OrderedDict
import hashlib
import math
import re
import threading
from urllib.parse import urlsplit


def _seconds(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def _header(headers, name):
    if headers is None:
        return None
    value = headers.get(name)
    return value if isinstance(value, str) else None


def _route(request):
    parts = urlsplit(request.full_url).path.split("/")[3:]
    major = ()
    if len(parts) >= 2 and parts[0] in ("channels", "guilds", "webhooks"):
        major = (parts[0], parts[1])
    route = tuple(":id" if re.fullmatch(r"[0-9]+", part) else part for part in parts)
    if parts and parts[0] == "invites" and len(parts) > 1:
        route = (parts[0], ":code", *route[2:])
    credential = hashlib.sha256((request.get_header("Authorization") or "").encode()).digest()
    return credential, major, (request.method, route)


class RateLimits:
    """Serialize requests from this plugin and remember active cooldowns.

    Bucket identifiers are learned from Discord, not guessed. Major resources
    and credentials remain isolated. Long cooldowns are reported to the caller.
    """

    def __init__(self, *, clock, capacity=2048):
        self.clock = clock
        self.capacity = capacity
        self.lock = threading.RLock()
        self.routes = OrderedDict()
        self.deadlines = OrderedDict()
        self.global_deadlines = OrderedDict()

    def _set(self, mapping, key, value):
        mapping[key] = value
        mapping.move_to_end(key)
        while len(mapping) > self.capacity:
            mapping.popitem(last=False)

    def _bucket(self, credential, major, route):
        learned = self.routes.get((credential, major, route))
        return credential, major, learned or route

    def delay(self, request):
        credential, major, route = _route(request)
        now = self.clock()
        for mapping in (self.deadlines, self.global_deadlines):
            for key in list(mapping):
                if mapping[key] <= now:
                    del mapping[key]
        return max(0.0, self.global_deadlines.get(credential, now) - now,
                   self.deadlines.get(self._bucket(credential, major, route), now) - now)

    def observe(self, request, headers, *, retry_after=None, globally_limited=False):
        credential, major, route = _route(request)
        route_key = credential, major, route
        previous = self._bucket(credential, major, route)
        learned = _header(headers, "X-RateLimit-Bucket")
        if learned:
            self._set(self.routes, route_key, learned)
        bucket = self._bucket(credential, major, route)
        if previous != bucket and previous in self.deadlines:
            self._set(self.deadlines, bucket,
                      max(self.deadlines.get(bucket, 0), self.deadlines[previous]))
        if globally_limited and retry_after is not None:
            self._set(self.global_deadlines, credential,
                      max(self.global_deadlines.get(credential, 0), self.clock() + retry_after))
            return
        reset = _seconds(_header(headers, "X-RateLimit-Reset-After"))
        delay = retry_after
        if _header(headers, "X-RateLimit-Remaining") == "0" and reset is not None:
            delay = max(delay or 0, reset)
        if delay is not None:
            self._set(self.deadlines, bucket,
                      max(self.deadlines.get(bucket, 0), self.clock() + delay))
