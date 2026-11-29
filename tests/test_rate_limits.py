
import io
import json
from unittest.mock import patch
from email.message import Message
from urllib.error import HTTPError

import pytest
from conftest import _load_plugin_module


class Response(io.BytesIO):
    status = 200

    def __init__(self, headers=None):
        super().__init__(b'{"ok":true}')
        self.headers = headers or {}


def error(headers, body):
    msg = Message()
    for key, value in headers.items():
        msg[key] = value
    return HTTPError("https://discord.com/api/v10/channels/1/messages", 429, "rate limit",
                     msg, io.BytesIO(json.dumps(body).encode()))


@pytest.fixture
def client():
    module = _load_plugin_module()
    now = [100.]
    module._rate_limits.clock = lambda: now[0]
    def advance(delay):
        now[0] += delay
    with patch.object(module.time, "sleep", side_effect=advance) as sleep:
        yield module, sleep, now


def test_exhausted_bucket_delays_next_request(client):
    p, sleep, _ = client
    headers = {"X-RateLimit-Bucket":"bucket", "X-RateLimit-Remaining":"0",
               "X-RateLimit-Reset-After":"2"}
    with patch.object(p, "_urlopen", side_effect=[Response(headers), Response()]):
        p._discord_request("GET", "/channels/1/messages", "fixture")
        p._discord_request("GET", "/channels/1/messages?limit=20", "fixture")
    sleep.assert_called_once_with(2)


def test_major_resources_are_independent(client):
    p, sleep, _ = client
    headers = {"X-RateLimit-Bucket":"bucket", "X-RateLimit-Remaining":"0",
               "X-RateLimit-Reset-After":"2"}
    with patch.object(p, "_urlopen", side_effect=[Response(headers), Response()]):
        p._discord_request("GET", "/channels/1/messages", "fixture")
        p._discord_request("GET", "/channels/2/messages", "fixture")
    sleep.assert_not_called()


def test_known_shared_bucket_applies_to_other_methods(client):
    p, sleep, _ = client
    headers = {"X-RateLimit-Bucket":"shared", "X-RateLimit-Remaining":"1"}
    exhausted = {"X-RateLimit-Bucket":"shared", "X-RateLimit-Remaining":"0",
                 "X-RateLimit-Reset-After":"3"}
    with patch.object(p, "_urlopen", side_effect=[Response(headers), Response(exhausted), Response()]):
        p._discord_request("GET", "/channels/1/messages", "fixture")
        p._discord_request("POST", "/channels/1/messages", "fixture", {})
        p._discord_request("GET", "/channels/1/messages", "fixture")
    sleep.assert_called_once_with(3)


def test_global_cooldown_applies_across_routes_not_credentials(client):
    p, sleep, now = client
    exc = error({"Retry-After":"60","X-RateLimit-Scope":"global"}, {"global":True,"retry_after":60})
    with patch.object(p, "_urlopen", side_effect=[exc, Response(), Response()]) as net:
        with pytest.raises(p.DiscordAPIError):
            p._discord_request("GET", "/channels/1/messages", "fixture")
        with pytest.raises(p.DiscordAPIError) as caught:
            p._discord_request("GET", "/guilds/2/roles", "fixture")
        assert caught.value.retry_after == 60
        assert net.call_count == 1
        p._discord_request("GET", "/guilds/2/roles", "another-fixture")
        now[0] += 60
        p._discord_request("GET", "/guilds/2/roles", "fixture")
    sleep.assert_not_called()


def test_retry_preserves_single_wait(client):
    p, sleep, _ = client
    exc = error({"Retry-After":"1"}, {"retry_after":1})
    with patch.object(p, "_urlopen", side_effect=[exc, Response()]) as net:
        assert p._discord_request("GET", "/channels/1/messages", "fixture") == {"ok":True}
        assert net.call_count == 2
    sleep.assert_called_once_with(1)


def test_long_success_cooldown_does_not_contact_discord(client):
    p, sleep, _ = client
    headers = {"X-RateLimit-Bucket":"bucket", "X-RateLimit-Remaining":"0",
               "X-RateLimit-Reset-After":"25"}
    with patch.object(p, "_urlopen", return_value=Response(headers)) as net:
        p._discord_request("GET", "/channels/1/messages", "fixture")
        with pytest.raises(p.DiscordAPIError) as caught:
            p._discord_request("GET", "/channels/1/messages", "fixture")
        assert caught.value.retry_after == 25
        net.assert_called_once()
    sleep.assert_not_called()


def test_non_major_message_ids_share_route(client):
    p, sleep, _ = client
    headers = {"X-RateLimit-Bucket":"bucket","X-RateLimit-Remaining":"0","X-RateLimit-Reset-After":"1"}
    with patch.object(p, "_urlopen", side_effect=[Response(headers), Response()]):
        p._discord_request("DELETE", "/channels/1/messages/2", "fixture")
        p._discord_request("DELETE", "/channels/1/messages/3", "fixture")
    sleep.assert_called_once_with(1)


def test_retry_reports_longer_bucket_reset(client):
    p, sleep, _ = client
    exc = error({"Retry-After":"1","X-RateLimit-Remaining":"0",
                 "X-RateLimit-Reset-After":"25"}, {"retry_after":1})
    with patch.object(p, "_urlopen", side_effect=exc) as net:
        with pytest.raises(p.DiscordAPIError) as caught:
            p._discord_request("GET", "/channels/1/messages", "fixture")
        assert caught.value.retry_after == 25
        net.assert_called_once()
    sleep.assert_not_called()
