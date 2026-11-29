"""Unit tests for the Discord server admin plugin.

No real Discord bot token or network access is required — all HTTP
calls are mocked. Run with: pytest tests/
"""

from unittest.mock import MagicMock, patch

import pytest

from conftest import _load_plugin_module

dsa = _load_plugin_module()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    with patch.object(dsa, "_load_config", return_value={}):
        yield


@pytest.fixture(autouse=True)
def _with_token(monkeypatch):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "test-bot-token")


class TestNoToken:
    def test_channels_handler_requires_token(self, monkeypatch):
        monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
        result = dsa._channels_handler({"action": "list_channels", "guild_id": "1"})
        assert "DISCORD_BOT_TOKEN not set" in result

    def test_roles_handler_requires_token(self, monkeypatch):
        monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
        result = dsa._roles_members_handler({"action": "list_roles", "guild_id": "1"})
        assert "DISCORD_BOT_TOKEN not set" in result


class TestResolveColor:
    def test_hex_with_hash(self):
        assert dsa._resolve_color("#5865F2") == 0x5865F2

    def test_hex_without_hash(self):
        assert dsa._resolve_color("5865F2") == 0x5865F2

    def test_int_passthrough(self):
        assert dsa._resolve_color(123456) == 123456

    def test_invalid_color_rejected(self):
        with pytest.raises(ValueError, match="color"):
            dsa._resolve_color("not-a-color")

    def test_none_returns_none(self):
        assert dsa._resolve_color(None) is None


class TestResolvePermissions:
    def test_named_permissions_combine(self):
        result = dsa._resolve_permissions(["view_channel", "send_messages"], None)
        expected = dsa.PERMISSION_BITS["view_channel"] | dsa.PERMISSION_BITS["send_messages"]
        assert result == str(expected)

    def test_unknown_name_rejected(self):
        with pytest.raises(ValueError, match="Unknown permission"):
            dsa._resolve_permissions(["not_a_real_permission"], None)

    def test_raw_permissions_used(self):
        assert dsa._resolve_permissions(None, 12345) == "12345"

    def test_raw_and_named_combine(self):
        result = dsa._resolve_permissions(["view_channel"], 1)
        expected = dsa.PERMISSION_BITS["view_channel"] | 1
        assert result == str(expected)

    def test_both_none_returns_none(self):
        assert dsa._resolve_permissions(None, None) is None


class TestDestructiveGate:
    def test_denied_by_default(self):
        assert dsa._destructive_allowed("delete_channel") is False

    def test_allowed_when_listed(self):
        with patch.object(dsa, "_load_config", return_value={"destructive_actions": ["delete_channel"]}):
            assert dsa._destructive_allowed("delete_channel") is True

    def test_csv_string_form_accepted(self):
        with patch.object(dsa, "_load_config", return_value={"destructive_actions": "delete_channel, kick_member"}):
            assert dsa._destructive_allowed("delete_channel") is True
            assert dsa._destructive_allowed("kick_member") is True
            assert dsa._destructive_allowed("ban_member") is False

    def test_non_destructive_actions_always_allowed(self):
        assert dsa._destructive_allowed("create_channel") is True
        assert dsa._destructive_allowed("update_role") is True


class TestChannels:
    def _mock_channel(self, **overrides):
        base = {"id": "900", "name": "general", "type": 0, "parent_id": None, "position": 0, "topic": None}
        base.update(overrides)
        return base

    def test_list_channels(self):
        channels = [self._mock_channel(id="1"), self._mock_channel(id="2", type=4)]
        with patch.object(dsa, "_discord_request", return_value=channels) as mock_req:
            result = dsa._channels_handler({"action": "list_channels", "guild_id": "111"})
        import json
        data = json.loads(result)
        assert data["success"] is True
        assert len(data["channels"]) == 2
        mock_req.assert_called_once_with("GET", "/guilds/111/channels", "test-bot-token")

    def test_list_categories_filters_type_4(self):
        channels = [self._mock_channel(id="1", type=0), self._mock_channel(id="2", type=4)]
        with patch.object(dsa, "_discord_request", return_value=channels):
            result = dsa._channels_handler({"action": "list_categories", "guild_id": "111"})
        import json
        data = json.loads(result)
        assert len(data["categories"]) == 1
        assert data["categories"][0]["id"] == "2"

    def test_create_category(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_channel(type=4, name="PROJETS")) as mock_req:
            result = dsa._channels_handler({"action": "create_category", "guild_id": "111", "name": "PROJETS"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("POST", "/guilds/111/channels", "test-bot-token", {"name": "PROJETS", "type": 4})

    def test_create_channel_unknown_type(self):
        result = dsa._channels_handler({"action": "create_channel", "guild_id": "111", "name": "x", "type": "bogus"})
        assert "Unknown channel type" in result

    def test_create_channel_valid(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_channel(name="dev")) as mock_req:
            result = dsa._channels_handler({
                "action": "create_channel", "guild_id": "111", "name": "dev",
                "type": "text", "category_id": "50", "topic": "dev talk",
            })
        import json
        assert json.loads(result)["success"] is True
        body = mock_req.call_args.args[3]
        assert body == {"name": "dev", "type": 0, "parent_id": "50", "topic": "dev talk"}

    def test_update_channel_no_fields_errors(self):
        result = dsa._channels_handler({"action": "update_channel", "channel_id": "900"})
        assert "needs at least one" in result

    def test_update_channel_rename(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_channel(name="renamed")) as mock_req:
            result = dsa._channels_handler({"action": "update_channel", "channel_id": "900", "name": "renamed"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("PATCH", "/channels/900", "test-bot-token", {"name": "renamed"})

    def test_update_channel_clear_category(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_channel()) as mock_req:
            dsa._channels_handler({"action": "update_channel", "channel_id": "900", "category_id": None})
        body = mock_req.call_args.args[3]
        assert body == {"parent_id": None}

    def test_archive_channel_adds_prefix(self):
        with patch.object(dsa, "_discord_request", side_effect=[
            self._mock_channel(name="old-project"),
            self._mock_channel(name="archive-old-project"),
        ]) as mock_req:
            result = dsa._channels_handler({"action": "archive_channel", "channel_id": "900"})
        import json
        assert json.loads(result)["success"] is True
        patch_call = mock_req.call_args_list[1]
        assert patch_call.args[3]["name"] == "archive-old-project"

    def test_archive_channel_does_not_double_prefix(self):
        with patch.object(dsa, "_discord_request", side_effect=[
            self._mock_channel(name="archive-old-project"),
            self._mock_channel(name="archive-old-project"),
        ]) as mock_req:
            dsa._channels_handler({"action": "archive_channel", "channel_id": "900"})
        patch_call = mock_req.call_args_list[1]
        assert patch_call.args[3]["name"] == "archive-old-project"

    def test_archive_channel_moves_to_category(self):
        with patch.object(dsa, "_discord_request", side_effect=[
            self._mock_channel(name="proj"),
            self._mock_channel(name="archive-proj"),
        ]) as mock_req:
            dsa._channels_handler({"action": "archive_channel", "channel_id": "900", "archive_category_id": "999"})
        patch_call = mock_req.call_args_list[1]
        assert patch_call.args[3]["parent_id"] == "999"

    def test_delete_channel_blocked_by_default(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._channels_handler({"action": "delete_channel", "channel_id": "900"})
        assert "requires explicit opt-in" in result
        mock_req.assert_not_called()

    def test_delete_channel_allowed_when_configured(self):
        with patch.object(dsa, "_load_config", return_value={"destructive_actions": ["delete_channel"]}), \
             patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._channels_handler({"action": "delete_channel", "channel_id": "900"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("DELETE", "/channels/900", "test-bot-token")

    def test_delete_channel_dry_run_bypasses_gate(self):
        # dry_run never calls the API, so it's safe to preview even when
        # the destructive action isn't enabled yet.
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._channels_handler({"action": "delete_channel", "channel_id": "900", "dry_run": True})
        import json
        data = json.loads(result)
        assert data["dry_run"] is True
        mock_req.assert_not_called()

    def test_set_channel_permission(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._channels_handler({
                "action": "set_channel_permission", "channel_id": "900",
                "target_id": "50", "target_type": "role", "allow": ["view_channel"], "deny": ["send_messages"],
            })
        import json
        assert json.loads(result)["success"] is True
        body = mock_req.call_args.args[3]
        assert body["id"] == "50"
        assert body["type"] == 0
        assert body["allow"] == str(dsa.PERMISSION_BITS["view_channel"])
        assert body["deny"] == str(dsa.PERMISSION_BITS["send_messages"])

    def test_set_channel_permission_member_type(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            dsa._channels_handler({
                "action": "set_channel_permission", "channel_id": "900",
                "target_id": "50", "target_type": "member",
            })
        assert mock_req.call_args.args[3]["type"] == 1

    def test_unknown_action(self):
        result = dsa._channels_handler({"action": "bogus"})
        assert "Unknown discord_channels action" in result

    def test_missing_required_arg(self):
        result = dsa._channels_handler({"action": "create_channel", "name": "x", "type": "text"})
        assert "Missing required argument" in result

    def test_create_channel_with_voice_and_slowmode_fields(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_channel(type=2)) as mock_req:
            dsa._channels_handler({
                "action": "create_channel", "guild_id": "111", "name": "voice-chat", "type": "voice",
                "bitrate": 64000, "user_limit": 5, "slowmode_seconds": 10,
            })
        body = mock_req.call_args.args[3]
        assert body["bitrate"] == 64000
        assert body["user_limit"] == 5
        assert body["rate_limit_per_user"] == 10

    def test_update_channel_slowmode_only(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_channel()) as mock_req:
            dsa._channels_handler({"action": "update_channel", "channel_id": "900", "slowmode_seconds": 30})
        assert mock_req.call_args.args[3] == {"rate_limit_per_user": 30}

    def test_reorder_channels_needs_positions(self):
        result = dsa._channels_handler({"action": "reorder_channels", "guild_id": "111"})
        assert "needs 'positions'" in result

    def test_reorder_channels(self):
        positions = [{"id": "1", "position": 0}, {"id": "2", "position": 1}]
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._channels_handler({"action": "reorder_channels", "guild_id": "111", "positions": positions})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("PATCH", "/guilds/111/channels", "test-bot-token", positions)

    def test_create_webhook(self):
        with patch.object(dsa, "_discord_request", return_value={"id": "700", "name": "notifier", "token": "abc"}) as mock_req:
            result = dsa._channels_handler({"action": "create_webhook", "channel_id": "900", "name": "notifier"})
        import json
        data = json.loads(result)
        assert data["success"] is True
        assert data["webhook"]["url"] == "https://discord.com/api/webhooks/700/abc"
        mock_req.assert_called_once_with("POST", "/channels/900/webhooks", "test-bot-token", {"name": "notifier"})

    def test_list_webhooks(self):
        with patch.object(dsa, "_discord_request", return_value=[{"id": "700", "name": "notifier"}]):
            result = dsa._channels_handler({"action": "list_webhooks", "channel_id": "900"})
        import json
        assert json.loads(result)["webhooks"] == [{"id": "700", "name": "notifier"}]

    def test_delete_webhook(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._channels_handler({"action": "delete_webhook", "webhook_id": "700"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("DELETE", "/webhooks/700", "test-bot-token")

    def test_send_message_empty_content_errors(self):
        result = dsa._channels_handler({"action": "send_message", "channel_id": "900", "content": "  "})
        assert "content" in result and "file_path" in result

    def test_send_message_too_long_errors(self):
        result = dsa._channels_handler({"action": "send_message", "channel_id": "900", "content": "x" * 2001})
        assert "2000" in result

    def test_send_message_default_denies_all_mentions(self):
        with patch.object(dsa, "_discord_request", return_value={"id": "1"}) as mock_req:
            dsa._channels_handler({"action": "send_message", "channel_id": "900", "content": "hi"})
        body = mock_req.call_args[0][3]
        assert body["allowed_mentions"] == {"parse": []}

    def test_send_message_explicit_mentions_allowed(self):
        with patch.object(dsa, "_discord_request", return_value={"id": "1"}):
            with patch.object(dsa, "_discord_request", return_value={"id": "1"}) as mock_req:
                dsa._channels_handler({
                    "action": "send_message", "channel_id": "900", "content": "hi",
                    "mention_user_ids": ["285069686524084225"],
                })
        body = mock_req.call_args[0][3]
        assert body["allowed_mentions"] == {"parse": [], "users": ["285069686524084225"]}

    def test_send_message_success(self):
        with patch.object(dsa, "_discord_request", return_value={"id": "555"}) as mock_req:
            result = dsa._channels_handler({"action": "send_message", "channel_id": "900", "content": "hello team"})
        import json
        data = json.loads(result)
        assert data["success"] is True
        assert data["message_id"] == "555"
        mock_req.assert_called_once_with(
            "POST", "/channels/900/messages", "test-bot-token",
            {"content": "hello team", "allowed_mentions": {"parse": []}},
        )

    def test_send_message_reply_to(self):
        with patch.object(dsa, "_discord_request", return_value={"id": "556"}) as mock_req:
            dsa._channels_handler({
                "action": "send_message", "channel_id": "900", "content": "following up",
                "reply_to_message_id": "554",
            })
        body = mock_req.call_args[0][3]
        assert body["message_reference"] == {"message_id": "554"}

    def test_send_message_dry_run(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._channels_handler({"action": "send_message", "channel_id": "900", "content": "preview", "dry_run": True})
        mock_req.assert_not_called()
        import json
        assert json.loads(result)["dry_run"] is True

    def test_list_messages_default_limit(self):
        with patch.object(dsa, "_discord_request", return_value=[
            {"id": "1", "author": {"username": "jarvis"}, "content": "hi", "timestamp": "t"}
        ]) as mock_req:
            result = dsa._channels_handler({"action": "list_messages", "channel_id": "900"})
        mock_req.assert_called_once_with("GET", "/channels/900/messages?limit=20", "test-bot-token")
        import json
        data = json.loads(result)
        assert data["messages"][0]["author"] == "jarvis"

    def test_list_messages_custom_limit(self):
        with patch.object(dsa, "_discord_request", return_value=[]) as mock_req:
            dsa._channels_handler({"action": "list_messages", "channel_id": "900", "limit": 5})
        mock_req.assert_called_once_with("GET", "/channels/900/messages?limit=5", "test-bot-token")

    def test_edit_message_empty_content_errors(self):
        result = dsa._channels_handler({"action": "edit_message", "channel_id": "900", "message_id": "1", "content": ""})
        assert "non-empty" in result

    def test_edit_message_success(self):
        with patch.object(dsa, "_discord_request", return_value={"id": "1"}) as mock_req:
            result = dsa._channels_handler({"action": "edit_message", "channel_id": "900", "message_id": "1", "content": "updated"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("PATCH", "/channels/900/messages/1", "test-bot-token", {"content": "updated", "allowed_mentions": {"parse": []}})

    def test_edit_message_dry_run(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            dsa._channels_handler({"action": "edit_message", "channel_id": "900", "message_id": "1", "content": "preview", "dry_run": True})
        mock_req.assert_not_called()

    def test_delete_message(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._channels_handler({"action": "delete_message", "channel_id": "900", "message_id": "1"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("DELETE", "/channels/900/messages/1", "test-bot-token")

    def test_send_message_with_file_uploads_via_multipart(self, tmp_path):
        f = tmp_path / "chart.png"
        f.write_bytes(b"\x89PNG\r\n\x1a\nfakepngbytes")
        with patch.object(dsa, "_discord_upload_file", return_value={"id": "999"}) as mock_upload:
            result = dsa._channels_handler({
                "action": "send_message", "channel_id": "900", "content": "here's the chart",
                "file_path": str(f),
            })
        import json
        assert json.loads(result)["success"] is True
        mock_upload.assert_called_once()
        assert mock_upload.call_args[0][4] == str(f)

    def test_send_message_file_only_no_content_ok(self, tmp_path):
        f = tmp_path / "chart.png"
        f.write_bytes(b"fake")
        with patch.object(dsa, "_discord_upload_file", return_value={"id": "1000"}) as mock_upload:
            result = dsa._channels_handler({"action": "send_message", "channel_id": "900", "file_path": str(f)})
        import json
        assert json.loads(result)["success"] is True
        body = mock_upload.call_args[0][3]
        assert "content" not in body

    def test_send_message_no_content_no_file_errors(self):
        result = dsa._channels_handler({"action": "send_message", "channel_id": "900"})
        assert "content" in result and "file_path" in result

    def test_send_message_dry_run_reports_file_path_without_reading(self, tmp_path):
        with patch.object(dsa, "_discord_upload_file") as mock_upload:
            result = dsa._channels_handler({
                "action": "send_message", "channel_id": "900", "content": "preview",
                "file_path": "/nonexistent/should-not-be-opened.png", "dry_run": True,
            })
        mock_upload.assert_not_called()
        import json
        data = json.loads(result)
        assert data["dry_run"] is True
        assert data["file_path"] == "/nonexistent/should-not-be-opened.png"


class TestUploadFile:
    def test_missing_file_raises(self):
        with pytest.raises(FileNotFoundError):
            dsa._discord_upload_file("POST", "/channels/1/messages", "tok", {"content": "x"}, "/no/such/file.png")

    def test_oversized_file_rejected(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dsa, "_MAX_UPLOAD_BYTES", 10)
        f = tmp_path / "big.png"
        f.write_bytes(b"x" * 100)
        with pytest.raises(ValueError, match="exceeds"):
            dsa._discord_upload_file("POST", "/channels/1/messages", "tok", {"content": "x"}, str(f))

    def test_uploads_real_bytes_via_urlopen(self, tmp_path, monkeypatch):
        import json
        f = tmp_path / "chart.png"
        f.write_bytes(b"\x89PNGfakebytes")

        captured = {}

        class _FakeResp:
            status = 200
            def read(self, *_a, **_kw):
                return json.dumps({"id": "42"}).encode("utf-8")
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def _fake_urlopen(req, timeout=None):
            captured["headers"] = dict(req.headers)
            captured["data"] = req.data
            return _FakeResp()

        monkeypatch.setattr(dsa.urllib.request, "urlopen", _fake_urlopen)
        result = dsa._discord_upload_file("POST", "/channels/1/messages", "tok", {"content": "hi"}, str(f))
        assert result["id"] == "42"
        assert b"chart.png" in captured["data"]
        assert b"\x89PNGfakebytes" in captured["data"]
        assert any(k.lower() == "content-type" and "multipart/form-data" in v for k, v in captured["headers"].items())


class TestRolesAndMembers:
    def _mock_role(self, **overrides):
        base = {"id": "50", "name": "role", "color": 0, "hoist": False, "mentionable": False, "permissions": "0", "position": 1}
        base.update(overrides)
        return base

    def test_create_role_with_color_and_permissions(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_role(name="Ops", color=0x5865F2)) as mock_req:
            result = dsa._roles_members_handler({
                "action": "create_role", "guild_id": "111", "name": "Ops",
                "color": "#5865F2", "permissions": ["manage_channels"], "hoist": True,
            })
        import json
        data = json.loads(result)
        assert data["success"] is True
        assert data["role"]["color"] == "#5865f2"
        body = mock_req.call_args.args[3]
        assert body["color"] == 0x5865F2
        assert body["permissions"] == str(dsa.PERMISSION_BITS["manage_channels"])
        assert body["hoist"] is True

    def test_update_role_no_fields_errors(self):
        result = dsa._roles_members_handler({"action": "update_role", "guild_id": "111", "role_id": "50"})
        assert "needs at least one" in result

    def test_update_role_recolor(self):
        with patch.object(dsa, "_discord_request", return_value=self._mock_role(color=255)) as mock_req:
            dsa._roles_members_handler({"action": "update_role", "guild_id": "111", "role_id": "50", "color": "0000FF"})
        assert mock_req.call_args.args[3]["color"] == 255

    def test_delete_role_blocked_by_default(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._roles_members_handler({"action": "delete_role", "guild_id": "111", "role_id": "50"})
        assert "requires explicit opt-in" in result
        mock_req.assert_not_called()

    def test_assign_role(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._roles_members_handler({"action": "assign_role", "guild_id": "111", "user_id": "7", "role_id": "50"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("PUT", "/guilds/111/members/7/roles/50", "test-bot-token")

    def test_remove_role(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            dsa._roles_members_handler({"action": "remove_role", "guild_id": "111", "user_id": "7", "role_id": "50"})
        mock_req.assert_called_once_with("DELETE", "/guilds/111/members/7/roles/50", "test-bot-token")

    def test_member_info(self):
        member = {"user": {"id": "7", "username": "maxime"}, "nick": "Boss", "roles": ["50"], "joined_at": "x", "communication_disabled_until": None}
        with patch.object(dsa, "_discord_request", return_value=member):
            result = dsa._roles_members_handler({"action": "member_info", "guild_id": "111", "user_id": "7"})
        import json
        data = json.loads(result)
        assert data["member"]["username"] == "maxime"
        assert data["member"]["nick"] == "Boss"

    def test_update_member_nickname(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            dsa._roles_members_handler({"action": "update_member", "guild_id": "111", "user_id": "7", "nickname": "Boss"})
        assert mock_req.call_args.args[3] == {"nick": "Boss"}

    def test_update_member_timeout_sets_future_timestamp(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            dsa._roles_members_handler({"action": "update_member", "guild_id": "111", "user_id": "7", "timeout_minutes": 10})
        body = mock_req.call_args.args[3]
        assert body["communication_disabled_until"].endswith("Z")

    def test_update_member_timeout_zero_clears(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            dsa._roles_members_handler({"action": "update_member", "guild_id": "111", "user_id": "7", "timeout_minutes": 0})
        assert mock_req.call_args.args[3]["communication_disabled_until"] is None

    def test_update_member_no_fields_errors(self):
        result = dsa._roles_members_handler({"action": "update_member", "guild_id": "111", "user_id": "7"})
        assert "needs at least one" in result

    def test_kick_member_blocked_by_default(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._roles_members_handler({"action": "kick_member", "guild_id": "111", "user_id": "7"})
        assert "requires explicit opt-in" in result
        mock_req.assert_not_called()

    def test_kick_member_dry_run_bypasses_gate(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._roles_members_handler({"action": "kick_member", "guild_id": "111", "user_id": "7", "dry_run": True})
        import json
        assert json.loads(result)["dry_run"] is True
        mock_req.assert_not_called()

    def test_ban_member_blocked_by_default(self):
        with patch.object(dsa, "_discord_request") as mock_req:
            result = dsa._roles_members_handler({"action": "ban_member", "guild_id": "111", "user_id": "7"})
        assert "requires explicit opt-in" in result
        mock_req.assert_not_called()

    def test_ban_member_allowed_when_configured(self):
        with patch.object(dsa, "_load_config", return_value={"destructive_actions": ["ban_member"]}), \
             patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._roles_members_handler({
                "action": "ban_member", "guild_id": "111", "user_id": "7", "delete_message_seconds": 3600,
            })
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("PUT", "/guilds/111/bans/7", "test-bot-token", {"delete_message_seconds": 3600})

    def test_reorder_roles_needs_positions(self):
        result = dsa._roles_members_handler({"action": "reorder_roles", "guild_id": "111"})
        assert "needs 'positions'" in result

    def test_reorder_roles(self):
        positions = [{"id": "50", "position": 2}]
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._roles_members_handler({"action": "reorder_roles", "guild_id": "111", "positions": positions})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("PATCH", "/guilds/111/roles", "test-bot-token", positions)

    def test_create_invite(self):
        with patch.object(dsa, "_discord_request", return_value={"code": "abc123"}) as mock_req:
            result = dsa._roles_members_handler({
                "action": "create_invite", "channel_id": "900", "max_age": 3600, "max_uses": 5, "temporary": True,
            })
        import json
        data = json.loads(result)
        assert data["invite"]["url"] == "https://discord.gg/abc123"
        mock_req.assert_called_once_with("POST", "/channels/900/invites", "test-bot-token", {"max_age": 3600, "max_uses": 5, "temporary": True})

    def test_list_invites(self):
        invites = [{"code": "abc", "channel": {"id": "900"}, "uses": 1, "max_uses": 0}]
        with patch.object(dsa, "_discord_request", return_value=invites):
            result = dsa._roles_members_handler({"action": "list_invites", "guild_id": "111"})
        import json
        assert json.loads(result)["invites"][0]["code"] == "abc"

    def test_revoke_invite(self):
        with patch.object(dsa, "_discord_request", return_value=None) as mock_req:
            result = dsa._roles_members_handler({"action": "revoke_invite", "invite_code": "abc123"})
        import json
        assert json.loads(result)["success"] is True
        mock_req.assert_called_once_with("DELETE", "/invites/abc123", "test-bot-token")

    def test_list_audit_log(self):
        with patch.object(dsa, "_discord_request", return_value={"audit_log_entries": [{"id": "1"}]}) as mock_req:
            result = dsa._roles_members_handler({"action": "list_audit_log", "guild_id": "111", "limit": 5})
        import json
        assert json.loads(result)["audit_log"] == [{"id": "1"}]
        mock_req.assert_called_once_with("GET", "/guilds/111/audit-logs?limit=5", "test-bot-token")

    def test_list_audit_log_no_limit(self):
        with patch.object(dsa, "_discord_request", return_value={"audit_log_entries": []}) as mock_req:
            dsa._roles_members_handler({"action": "list_audit_log", "guild_id": "111"})
        mock_req.assert_called_once_with("GET", "/guilds/111/audit-logs", "test-bot-token")

    def test_unknown_action(self):
        result = dsa._roles_members_handler({"action": "bogus"})
        assert "Unknown discord_roles_members action" in result


class TestErrorHandling:
    def test_403_gets_enriched_hint(self):
        with patch.object(dsa, "_discord_request", side_effect=dsa.DiscordAPIError(403, '{"message":"Missing Permissions"}')):
            result = dsa._channels_handler({"action": "create_channel", "guild_id": "111", "name": "x", "type": "text"})
        assert "MANAGE_CHANNELS" in result

    def test_generic_api_error(self):
        with patch.object(dsa, "_discord_request", side_effect=dsa.DiscordAPIError(500, "server error")):
            result = dsa._channels_handler({"action": "list_channels", "guild_id": "111"})
        assert "500" in result

    def test_unexpected_exception_caught(self):
        with patch.object(dsa, "_discord_request", side_effect=RuntimeError("boom")):
            result = dsa._channels_handler({"action": "list_channels", "guild_id": "111"})
        assert "discord_channels failed" in result


class TestRateLimitRetry:
    def test_429_retries_once_after_sleep(self):
        import urllib.error

        call_count = {"n": 0}

        def fake_urlopen(req, timeout):
            call_count["n"] += 1
            if call_count["n"] == 1:
                err = urllib.error.HTTPError(req.full_url, 429, "rate limited", {"Retry-After": "0"}, None)
                raise err
            resp = MagicMock()
            resp.status = 200
            resp.read.return_value = b'{"ok": true}'
            resp.__enter__ = lambda s: resp
            resp.__exit__ = lambda s, *a: False
            return resp

        with patch.object(dsa.urllib.request, "urlopen", side_effect=fake_urlopen), patch.object(dsa.time, "sleep"):
            result = dsa._discord_request("GET", "/guilds/1/channels", "tok")
        assert result == {"ok": True}
        assert call_count["n"] == 2


class TestRegister:
    def test_register_wires_both_tools(self):
        ctx = MagicMock()
        dsa.register(ctx)
        assert ctx.register_tool.call_count == 2
        names = {call.kwargs["name"] for call in ctx.register_tool.call_args_list}
        assert names == {"discord_channels", "discord_roles_members"}
