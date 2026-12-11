"""Regression coverage for identifying Discord messages with images."""
import json
from unittest.mock import patch

import pytest
from conftest import _load_plugin_module


@pytest.fixture
def plugin(monkeypatch):
    p = _load_plugin_module()
    monkeypatch.setattr(p, "_get_bot_token", lambda: "fixture-token")
    monkeypatch.setattr(p, "_load_config", lambda: {})
    return p


def call(p, action, **args):
    return json.loads(p._registered_channels_handler({"action": action, **args}))


def message(mid="3", **fields):
    return {
        "id": mid, "channel_id": "2", "author": {"id": "4", "username": "fixture"},
        "content": "", "attachments": [], "embeds": [], "type": 0, **fields,
    }


def test_two_image_posts_distinguishable_and_signed_url_preserved(plugin):
    url = "https://cdn.discordapp.com/attachments/2/5/catalog.png?ex=abc&is=def&hm=123"
    image = {"id": "5", "filename": "catalog.png", "content_type": "image/png",
             "url": url, "proxy_url": url, "width": 1920, "height": 1080, "size": 12345,
             "description": "catalog", "unexpected_private_field": "not returned"}
    posts = [message("3", attachments=[image]),
             message("6", attachments=[{**image, "id": "7", "filename": "other.png", "width": 800}])]
    with patch.object(plugin, "_discord_request", return_value=posts) as request:
        result = call(plugin, "list_messages", channel_id="2", limit=2)
    assert result["success"]
    first, second = result["messages"]
    assert first["attachments"][0]["url"] == url
    assert first["attachments"][0]["width"] == 1920
    assert first["attachments"][0]["filename"] == "catalog.png"
    assert second["attachments"][0]["filename"] == "other.png"
    assert "unexpected_private_field" not in first["attachments"][0]
    assert "content_visibility" not in first
    request.assert_called_once_with("GET", "/channels/2/messages?limit=2", "fixture-token")


def test_exact_read_includes_embeds_and_reaction_state(plugin):
    embed = {"type": "image", "image": {"url": "https://example.invalid/image.png",
             "proxy_url": "https://media.discordapp.net/external/example/image.png", "width": 640},
             "title": "fixture"}
    reaction = {"emoji": {"id": None, "name": "👍"}, "count": 2, "me": True}
    msg = message(embeds=[embed], reactions=[reaction])
    with patch.object(plugin, "_discord_request", return_value=msg) as request:
        result = call(plugin, "get_message", channel_id="2", message_id="3")
    assert result["message"]["embeds"] == [embed]
    assert result["message"]["reactions"] == [reaction]
    request.assert_called_once_with("GET", "/channels/2/messages/3", "fixture-token")


def test_absent_and_empty_media_not_claimed_to_be_visible(plugin):
    absent = {"id": "3", "channel_id": "2"}
    with patch.object(plugin, "_discord_request", return_value=[absent, message("6")]):
        first, second = call(plugin, "list_messages", channel_id="2")["messages"]
    assert first["attachments"] is None
    assert second["attachments"] == []
    assert first["content_visibility"] == second["content_visibility"] == "unknown_or_empty"


@pytest.mark.parametrize("response", [message("9"), message(channel_id="9"), {"id": "3"}, None])
def test_exact_read_rejects_inconsistent_identity(plugin, response):
    with patch.object(plugin, "_discord_request", return_value=response):
        result = call(plugin, "get_message", channel_id="2", message_id="3")
    assert "error" in result and "success" not in result


def test_get_message_scope_restriction(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {"allowed_channel_ids": ["9"]}})
    with patch.object(plugin, "_discord_request") as request:
        assert "error" in call(plugin, "get_message", channel_id="2", message_id="3")
        request.assert_not_called()


def test_get_message_action_allowlist(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {"allowed_actions": ["list_messages"]}})
    with patch.object(plugin, "_discord_request") as request:
        assert "error" in call(plugin, "get_message", channel_id="2", message_id="3")
        request.assert_not_called()


def test_get_message_allowed_in_verified_scope(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {
        "allowed_channel_ids": ["2"], "allowed_guild_ids": ["1"], "allowed_actions": ["get_message"]}})
    with patch.object(plugin, "_discord_request", side_effect=[
        {"id": "2", "guild_id": "1", "type": 0}, message()]) as request:
        assert call(plugin, "get_message", channel_id="2", message_id="3")["success"]
        assert [c.args[:2] for c in request.call_args_list] == [
            ("GET", "/channels/2"), ("GET", "/channels/2/messages/3")]


@pytest.mark.parametrize("args", [{"channel_id": "2"}, {"channel_id": "2", "message_id": "3/4"},
                                  {"channel_id": "2/3", "message_id": "3"}])
def test_get_message_invalid_ids_no_io(plugin, args):
    with patch.object(plugin, "_discord_request") as request:
        assert "error" in call(plugin, "get_message", **args)
        request.assert_not_called()


def test_get_message_403_sanitized(plugin):
    with patch.object(plugin, "_discord_request", side_effect=plugin.DiscordAPIError(
            403, '{"code":50013,"message":"fixture-private"}')):
        result = call(plugin, "get_message", channel_id="2", message_id="3")
    assert result["http_status"] == 403
    assert "READ_MESSAGE_HISTORY" in result["error"]
    assert "fixture-private" not in str(result)


def test_message_history_invalid_shape(plugin):
    with patch.object(plugin, "_discord_request", return_value={"message": "invalid"}):
        assert "error" in call(plugin, "list_messages", channel_id="2")

def test_scoped_get_message_missing_id_before_discovery(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {"allowed_channel_ids": ["2"]}})
    with patch.object(plugin, "_discord_request") as request:
        assert "error" in call(plugin, "get_message", channel_id="2")
        request.assert_not_called()


@pytest.mark.parametrize("scoped,expected", [("profile-fixture", "profile-fixture"), (None, None)])
def test_native_credential_resolution_does_not_borrow_ambient(monkeypatch, scoped, expected):
    import sys
    from types import ModuleType
    p = _load_plugin_module()
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "ambient-fixture")
    agent = ModuleType("agent")
    agent.__path__ = []
    scope = ModuleType("agent.secret_scope")
    scope.get_secret = lambda name: scoped if name == "DISCORD_BOT_TOKEN" else None
    monkeypatch.setitem(sys.modules, "agent", agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", scope)
    assert p._get_bot_token() == expected


def test_native_resolver_failure_is_not_bypassed(monkeypatch):
    import sys
    from types import ModuleType
    p = _load_plugin_module()
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "ambient-fixture")
    agent = ModuleType("agent")
    agent.__path__ = []
    scope = ModuleType("agent.secret_scope")
    def unscoped(name):
        raise RuntimeError("fixture-scope-error")
    scope.get_secret = unscoped
    monkeypatch.setitem(sys.modules, "agent", agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", scope)
    with pytest.raises(RuntimeError, match="fixture-scope-error"):
        p._get_bot_token()
