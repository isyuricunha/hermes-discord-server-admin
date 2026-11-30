import json
from unittest.mock import patch
import pytest
from conftest import _load_plugin_module


@pytest.fixture
def plugin(monkeypatch):
    p = _load_plugin_module()
    monkeypatch.setattr(p, "_get_bot_token", lambda: "fixture")
    monkeypatch.setattr(p, "_load_config", lambda: {})
    return p


def row(i):
    return {"id": str(i), "name": f"Guild {i}", "permissions": "8", "owner": False,
            "icon": None, "approximate_member_count": 42, "private_extra": "omit"}


def call(p, action="list_guilds", **kwargs):
    return json.loads(p._registered_roles_handler({"action": action, **kwargs}))


def test_discovery_no_id_no_approval(plugin):
    with patch.object(plugin, "_discord_request", return_value=[row(1), row(2)]) as req, patch.object(plugin, "request_native_approval") as approval:
        result = call(plugin)
    assert result["success"] and result["complete"] and result["count"] == 2
    assert result["guilds"][0]["permissions"] == "8"
    assert "private_extra" not in result["guilds"][0]
    req.assert_called_once_with("GET", "/users/@me/guilds?limit=200&with_counts=true", "fixture")
    approval.assert_not_called()


def test_paginate(plugin):
    with patch.object(plugin, "_discord_request", side_effect=[[row(i) for i in range(1,201)], [row(201)]]) as req:
        result = call(plugin)
    assert result["count"] == 201 and result["complete"]
    assert req.call_args.args[1].endswith("&after=200")


def test_bounded_and_resumable(plugin):
    with patch.object(plugin, "_discord_request", side_effect=[[row(i) for i in range(n*200+1,(n+1)*200+1)] for n in range(10)]):
        result = call(plugin)
    assert result["count"] == 2000 and result["complete"] is False and result["next_after"] == "2000"
    with patch.object(plugin, "_discord_request", return_value=[row(2001)]) as req:
        result = call(plugin, after="2000")
    assert result["complete"] and result["count"] == 1
    assert req.call_args.args[1].endswith("&after=2000")


def test_allowlist_filters_without_leaking(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {"allowed_guild_ids": ["201"]}})
    with patch.object(plugin, "_discord_request", side_effect=[[row(i) for i in range(1,201)], [row(201), row(202)]]):
        result = call(plugin)
    assert result["count"] == 1 and result["guilds"][0]["id"] == "201"
    assert result["complete"] and "next_after" not in result
    with patch.object(plugin, "_discord_request") as req:
        assert "error" in call(plugin, after="200")
        req.assert_not_called()


@pytest.mark.parametrize("scope", [{"allowed_guild_ids": []}, {"allowed_channel_ids": ["1"]},
                                  {"allowed_actions": ["list_roles"]}])
def test_denials_no_http(plugin, monkeypatch, scope):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": scope})
    with patch.object(plugin, "_discord_request") as req:
        assert "error" in call(plugin, dry_run=True)
        req.assert_not_called()


@pytest.mark.parametrize("bad", [None, {}, [None], [{"id":"x","name":"bad"}], [row(1),row(1)]])
def test_invalid_response(plugin, bad):
    with patch.object(plugin, "_discord_request", return_value=bad):
        assert "error" in call(plugin)


def test_repeated_page(plugin):
    with patch.object(plugin, "_discord_request", return_value=[row(i) for i in range(1,201)]):
        assert "error" in call(plugin)


def test_get_guild(plugin):
    with patch.object(plugin, "_discord_request", return_value={**row(1), "owner_id":"2", "features":["COMMUNITY"]}) as req:
        result = call(plugin, "get_guild", guild_id="1")
    assert result["success"] and result["guild"]["owner_id"] == "2"
    assert result["guild"]["approximate_member_count"] == 42
    req.assert_called_once_with("GET", "/guilds/1?with_counts=true", "fixture")


def test_get_wrong_identity(plugin):
    with patch.object(plugin, "_discord_request", return_value=row(2)):
        assert "error" in call(plugin, "get_guild", guild_id="1")


def test_get_scope_denial(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope":{"allowed_guild_ids":["2"]}})
    with patch.object(plugin, "_discord_request") as req:
        assert "error" in call(plugin, "get_guild", guild_id="1")
        req.assert_not_called()


@pytest.mark.parametrize("action,kwargs", [("get_guild",{}),("get_guild",{"guild_id":"x"}),
                                             ("list_guilds",{"guild_id":"1"}),("list_guilds",{"after":"x"})])
def test_invalid_args(plugin, action, kwargs):
    with patch.object(plugin, "_discord_request") as req:
        assert "error" in call(plugin, action, **kwargs)
        req.assert_not_called()


def test_api_failure(plugin):
    with patch.object(plugin, "_discord_request", side_effect=plugin.DiscordAPIError(403, '{}')):
        assert "error" in call(plugin)

def test_empty_list(plugin):
    with patch.object(plugin, "_discord_request", return_value=[]):
        result = call(plugin)
    assert result == {"success": True, "guilds": [], "count": 0, "complete": True}


def test_scoped_incomplete_has_no_cursor(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {"allowed_guild_ids": ["1"]}})
    with patch.object(plugin, "_discord_request", side_effect=[[row(i) for i in range(n*200+1,(n+1)*200+1)] for n in range(10)]):
        result = call(plugin)
    assert result["count"] == 1 and result["complete"] is False and "next_after" not in result


def test_get_channel_scope_denial(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_load_config", lambda: {"scope": {"allowed_channel_ids": ["2"]}})
    with patch.object(plugin, "_discord_request") as req:
        assert "error" in call(plugin, "get_guild", guild_id="1")
        req.assert_not_called()
