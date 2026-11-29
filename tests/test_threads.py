"""Exercise Discord thread requests without connecting to Discord."""

import io
import json
from collections import deque
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest
from conftest import _load_plugin_module

CHANNEL_ID = "100000000000000001"
THREAD_ID = "100000000000000002"
GUILD_ID = "100000000000000003"


class Response(io.BytesIO):
    status = 200


@pytest.fixture
def discord(monkeypatch):
    plugin = _load_plugin_module()
    sent = []
    responses = deque()

    def urlopen(request, *, timeout):
        url = urlsplit(request.full_url)
        assert (url.scheme, url.netloc) == ("https", "discord.com")
        sent.append((request.method, url.path, json.loads(request.data) if request.data else None))
        assert responses, "Unexpected Discord request"
        response = responses.popleft()
        if isinstance(response, Exception):
            raise response
        return Response(json.dumps(response).encode())

    monkeypatch.setattr(plugin, "_get_bot_token", lambda: "fixture-token")
    monkeypatch.setattr(plugin, "_load_config", lambda: {})
    monkeypatch.setattr(plugin, "_urlopen", urlopen)
    return plugin, sent, responses


def test_create_forum_post_sends_first_message_with_mentions_disabled(discord):
    plugin, sent, responses = discord
    responses.extend([
        {"id": CHANNEL_ID, "type": 15, "guild_id": GUILD_ID},
        {"id": THREAD_ID, "parent_id": CHANNEL_ID, "type": 11, "guild_id": GUILD_ID,
         "message": {"id": THREAD_ID, "channel_id": THREAD_ID}},
    ])

    result = json.loads(plugin._channels_handler({
        "action": "create_thread", "channel_id": CHANNEL_ID, "type": "forum",
        "name": "Setup guide", "content": "@everyone, read the guide.",
    }))

    assert result == {
        "success": True, "channel_id": CHANNEL_ID, "thread_id": THREAD_ID,
        "thread_url": f"https://discord.com/channels/{GUILD_ID}/{THREAD_ID}",
        "message_id": THREAD_ID,
    }
    assert sent == [
        ("GET", f"/api/v10/channels/{CHANNEL_ID}", None),
        ("POST", f"/api/v10/channels/{CHANNEL_ID}/threads", {
            "name": "Setup guide",
            "message": {"content": "@everyone, read the guide.", "allowed_mentions": {"parse": []}},
        }),
    ]
    assert not responses


def test_forum_dry_run_previews_post_without_network(discord):
    plugin, sent, _ = discord
    result = json.loads(plugin._channels_handler({
        "action": "create_thread", "channel_id": CHANNEL_ID, "type": "forum",
        "name": "Setup guide", "content": "Get started.", "dry_run": True,
    }))

    assert result["dry_run"] is True
    assert result["method"] == "POST"
    assert result["path"] == f"/channels/{CHANNEL_ID}/threads"
    assert result["body"] == {
        "name": "Setup guide",
        "message": {"content": "Get started.", "allowed_mentions": {"parse": []}},
    }
    assert sent == []


def test_create_thread_checks_parent_type_before_posting(discord):
    plugin, sent, responses = discord
    responses.append({"id": CHANNEL_ID, "type": 0, "guild_id": GUILD_ID})

    result = json.loads(plugin._channels_handler({
        "action": "create_thread", "channel_id": CHANNEL_ID, "type": "forum",
        "name": "Setup guide", "content": "Get started.",
    }))

    assert "parent channel is text" in result["error"]
    assert sent == [("GET", f"/api/v10/channels/{CHANNEL_ID}", None)]


def create_thread(plugin, **overrides):
    return json.loads(plugin._channels_handler({
        "action": "create_thread", "channel_id": CHANNEL_ID, "type": "text",
        "name": "Setup guide", "content": "Read the guide.", **overrides,
    }))


@pytest.mark.parametrize(("parent_type", "parent_kind", "thread_kind", "from_message"), [
    ("text", 0, 11, False), ("text", 0, 11, True), ("announcement", 5, 10, True),
])
def test_starter_message_is_posted_inside_the_confirmed_thread(
    discord, parent_type, parent_kind, thread_kind, from_message,
):
    plugin, sent, responses = discord
    message_id = "100000000000000004"
    responses.extend([
        {"id": CHANNEL_ID, "type": parent_kind, "guild_id": GUILD_ID},
        {"id": THREAD_ID, "parent_id": CHANNEL_ID, "type": thread_kind, "guild_id": GUILD_ID},
        {"id": message_id, "channel_id": THREAD_ID},
    ])
    options = {"message_id": THREAD_ID} if from_message else {}

    result = create_thread(plugin, type=parent_type, **options)

    assert result["thread_id"] == THREAD_ID
    assert result["message_id"] == message_id
    assert sent == [
        ("GET", f"/api/v10/channels/{CHANNEL_ID}", None),
        ("POST", f"/api/v10/channels/{CHANNEL_ID}"
         + (f"/messages/{THREAD_ID}" if from_message else "") + "/threads",
         {"name": "Setup guide"} if from_message else {"name": "Setup guide", "type": 11}),
        ("POST", f"/api/v10/channels/{THREAD_ID}/messages", {
            "content": "Read the guide.", "allowed_mentions": {"parse": []},
        }),
    ]


def test_text_dry_run_previews_both_writes_without_network(discord):
    plugin, sent, _ = discord

    result = create_thread(plugin, dry_run=True)

    assert result["dry_run"] is True
    assert result["path"] == f"/channels/{CHANNEL_ID}/threads"
    assert result["body"]["type"] == 11
    assert result["follow_up"] == {
        "path": "/channels/{thread_id}/messages", "method": "POST",
        "body": {"content": "Read the guide.", "allowed_mentions": {"parse": []}},
    }
    assert sent == []


def test_first_message_timeout_returns_existing_thread_without_recreating_it(discord):
    plugin, sent, responses = discord
    responses.extend([
        {"id": CHANNEL_ID, "type": 0, "guild_id": GUILD_ID},
        {"id": THREAD_ID, "parent_id": CHANNEL_ID, "type": 11, "guild_id": GUILD_ID},
        TimeoutError("transport details must not be echoed"),
    ])

    result = create_thread(plugin)

    assert "Thread created" in result["error"]
    assert "transport details" not in result["error"]
    assert result["thread_url"] == f"https://discord.com/channels/{GUILD_ID}/{THREAD_ID}"
    assert result["thread_id"] == THREAD_ID
    assert result["retry_safe"] is False
    assert [method for method, _, _ in sent] == ["GET", "POST", "POST"]


def test_create_timeout_reports_unknown_outcome_without_resending(discord):
    plugin, sent, responses = discord
    responses.extend([
        {"id": CHANNEL_ID, "type": 0, "guild_id": GUILD_ID},
        TimeoutError("transport details must not be echoed"),
    ])

    result = create_thread(plugin)

    assert "before retrying" in result["error"]
    assert "transport details" not in result["error"]
    assert "thread_id" not in result
    assert result["retry_safe"] is False
    assert [method for method, _, _ in sent] == ["GET", "POST"]


def test_unexpected_thread_receipt_does_not_send_to_parent(discord):
    plugin, sent, responses = discord
    responses.extend([
        {"id": CHANNEL_ID, "type": 0, "guild_id": GUILD_ID},
        {"id": CHANNEL_ID, "parent_id": CHANNEL_ID, "type": 11, "guild_id": GUILD_ID},
    ])

    result = create_thread(plugin)

    assert result["retry_safe"] is False
    assert "thread_id" not in result
    assert [method for method, _, _ in sent] == ["GET", "POST"]


def get_channel(plugin, channel_id):
    return json.loads(plugin._channels_handler({"action": "get_channel", "channel_id": channel_id}))


def test_get_channel_reports_forum_tag_options(discord):
    plugin, sent, responses = discord
    tag = {"id": "100000000000000004", "name": "Guides", "moderated": False}
    responses.append({
        "id": CHANNEL_ID, "name": "How-to", "type": 15, "guild_id": GUILD_ID,
        "flags": 1 << 4, "available_tags": [tag],
    })

    result = get_channel(plugin, CHANNEL_ID)

    assert result["channel"]["type"] == "forum"
    assert result["channel"]["guild_id"] == GUILD_ID
    assert result["channel"]["requires_tag"] is True
    assert result["channel"]["available_tags"] == [tag]
    assert sent == [("GET", f"/api/v10/channels/{CHANNEL_ID}", None)]


def test_get_channel_reads_back_the_exact_thread(discord):
    plugin, sent, responses = discord
    responses.append({
        "id": THREAD_ID, "name": "Setup guide", "type": 11,
        "guild_id": GUILD_ID, "parent_id": CHANNEL_ID,
    })

    result = get_channel(plugin, THREAD_ID)

    assert result["channel"]["id"] == THREAD_ID
    assert result["channel"]["parent_id"] == CHANNEL_ID
    assert result["channel"]["type"] == "public_thread"
    assert sent == [("GET", f"/api/v10/channels/{THREAD_ID}", None)]


@pytest.mark.parametrize(("parent_type", "parent_kind"), [("forum", 15), ("media", 16)])
def test_create_thread_applies_explicit_tags(discord, parent_type, parent_kind):
    plugin, sent, responses = discord
    tag_id = "100000000000000004"
    responses.extend([
        {"id": CHANNEL_ID, "type": parent_kind, "guild_id": GUILD_ID, "flags": 1 << 4,
         "available_tags": [{"id": tag_id, "name": "Guides", "moderated": False}]},
        {"id": THREAD_ID, "parent_id": CHANNEL_ID, "type": 11, "guild_id": GUILD_ID,
         "message": {"id": THREAD_ID, "channel_id": THREAD_ID}},
    ])

    result = create_thread(plugin, type=parent_type, applied_tags=[tag_id])

    assert result["success"] is True
    assert sent[1][2]["applied_tags"] == [tag_id]
    assert len(sent) == 2


@pytest.mark.parametrize(("applied_tags", "expected_error"), [
    (None, "requires at least one tag"),
    (["100000000000000005"], "not available in the parent channel"),
])
def test_forum_tag_checks_do_not_guess_or_write(discord, applied_tags, expected_error):
    plugin, sent, responses = discord
    responses.append({
        "id": CHANNEL_ID, "type": 15, "guild_id": GUILD_ID, "flags": 1 << 4,
        "available_tags": [{"id": "100000000000000004", "name": "Guides", "moderated": False}],
    })

    result = create_thread(plugin, type="forum", applied_tags=applied_tags)

    assert expected_error in result["error"]
    assert sent == [("GET", f"/api/v10/channels/{CHANNEL_ID}", None)]


@pytest.mark.parametrize(("options", "field"), [
    ({"channel_id": CHANNEL_ID + "/messages"}, "channel_id"),
    ({"channel_id": "18446744073709551616"}, "channel_id"),
    ({"channel_id": 100000000000000001}, "channel_id"),
    ({"type": "voice"}, "parent type"),
    ({"name": "  "}, "name"),
    ({"name": "x" * 101}, "name"),
    ({"content": "x" * 2001}, "content"),
    ({"type": "forum", "content": None}, "content"),
    ({"type": "announcement"}, "existing message"),
    ({"message_id": "../../threads"}, "message_id"),
    ({"applied_tags": ["100000000000000004"]}, "applied_tags"),
    ({"type": "forum", "applied_tags": ["123?limit=5"]}, "applied_tags"),
    ({"type": "forum", "applied_tags": ["123", "123"]}, "applied_tags"),
    ({"dry_run": "false"}, "dry_run"),
])
def test_invalid_thread_input_makes_no_requests(discord, options, field):
    plugin, sent, _ = discord

    result = create_thread(plugin, **options)

    assert field in result["error"]
    assert sent == []


def test_get_channel_rejects_mismatched_response(discord):
    plugin, _, responses = discord
    responses.append({"id": THREAD_ID, "type": 15, "guild_id": GUILD_ID})

    result = get_channel(plugin, CHANNEL_ID)

    assert "error" in result
    assert "channel" not in result


@pytest.mark.parametrize(("parent_type", "parent_kind", "permission"), [
    ("forum", 15, "SEND_MESSAGES"), ("text", 0, "CREATE_PUBLIC_THREADS"),
])
def test_thread_permission_error_has_safe_diagnostics(discord, parent_type, parent_kind, permission):
    plugin, sent, responses = discord
    responses.extend([
        {"id": CHANNEL_ID, "type": parent_kind, "guild_id": GUILD_ID},
        HTTPError("https://discord.com", 403, "Forbidden", Message(),
                  io.BytesIO(b'{"code": 50013, "message": "private response text"}')),
    ])

    result = create_thread(plugin, type=parent_type)

    assert result["http_status"] == 403
    assert permission in result["error"]
    assert "private response text" not in result["error"]
    assert [method for method, _, _ in sent] == ["GET", "POST"]


def test_registered_tool_schema_exposes_both_thread_actions(discord):
    plugin, _, _ = discord
    registered = {}

    class Registry:
        def register_tool(self, **tool):
            registered[tool["name"]] = tool

    plugin.register(Registry())

    properties = registered["discord_channels"]["schema"]["parameters"]["properties"]
    assert {"create_thread", "get_channel"} <= set(properties["action"]["enum"])
    assert "applied_tags" in properties
