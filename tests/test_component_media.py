"""Discord Components V2 and forwarded-message read regressions."""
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


def call(p, action, raw, **args):
    with patch.object(p, "_discord_request", return_value=raw) as req:
        result = json.loads(p._registered_channels_handler({"action": action, **args}))
    assert req.call_count == 1
    return result


def msg(mid="3", **kw):
    return {"id": mid, "channel_id": "2", "author": {"id": "4", "username": "fixture"},
            "type": 0, "content": "", "attachments": [], "embeds": [], "components": [], **kw}


def media(name="catalog.png", **kw):
    return {"url": "https://cdn.discordapp.com/attachments/2/5/" + name + "?ex=abc&is=def&hm=123",
            "proxy_url": "https://media.discordapp.net/attachments/2/5/" + name + "?ex=abc&is=def&hm=123",
            "content_type": "image/png", "width": 440, "height": 237, **kw}


def gallery(name="catalog.png"):
    return {"type": 12, "items": [{"media": media(name), "description": "fixture gallery"}]}


def container(name="catalog.png"):
    return {"type": 17, "components": [
        {"type": 9, "components": [{"type": 10, "content": "Catalog fixture"}],
         "accessory": {"type": 11, "media": media("thumbnail.png"), "spoiler": True}},
        gallery(name), {"type": 10, "content": "Footer"}]}


def warning_codes(r):
    return {w["code"] for w in r["warnings"]}


def test_direct_v2_media_and_text(plugin):
    r = call(plugin, "get_message", msg(flags=32768, components=[container()]), channel_id="2", message_id="3")
    m = r["message"]
    assert m["attachments"] == []
    assert "content_visibility" not in m
    assert [a["kind"] for a in m["component_media"]] == ["thumbnail", "gallery"]
    assert m["component_media"][0]["spoiler"] is True
    assert m["component_media"][0]["path"] == "components[0].components[0].accessory.media"
    assert m["component_media"][1]["inspection_url"] == media()["url"]
    assert [x["content"] for x in m["component_text"]] == ["Catalog fixture", "Footer"]
    assert warning_codes(r) == {"MEDIA_METADATA_ONLY"}


def test_forwarded_v2_multiple_snapshots_and_enclosing_identity(plugin):
    raw = msg(flags=16384, message_reference={"type": 1, "message_id": "99", "channel_id": "88"},
              message_snapshots=[{"message": {"flags": 32768, "content": "", "attachments": [], "embeds": [],
                                             "components": [container("catalog.png"), container("second.png")]}}])
    r = call(plugin, "get_message", raw, channel_id="2", message_id="3")
    m = r["message"]
    assert m["id"] == "3" and m["message_reference"]["message_id"] == "99"
    assert len(m["message_snapshots"][0]["component_media"]) == 4
    assert "content_visibility" not in m
    assert warning_codes(r) == {"MEDIA_METADATA_ONLY", "FORWARDED_MESSAGE"}
    assert all(w["message_ids"] == ["3"] for w in r["warnings"])
    assert "enclosing message ID" in next(w["message"] for w in r["warnings"] if w["code"] == "FORWARDED_MESSAGE")


def test_forwarded_legacy_attachment(plugin):
    raw = msg(flags=16384, message_snapshots=[{"message": {"attachments": [media()], "content": "", "embeds": []}}])
    r = call(plugin, "get_message", raw, channel_id="2", message_id="3")
    assert r["message"]["message_snapshots"][0]["attachments"][0]["url"] == media()["url"]
    assert warning_codes(r) == {"MEDIA_METADATA_ONLY", "FORWARDED_MESSAGE"}


@pytest.mark.parametrize("raw", [msg(flags=16384), msg(flags=16384,message_snapshots=[]),
                                 msg(flags=16384,message_snapshots=[{"message":None}]),
                                 msg(flags=32768,components=None)])
def test_missing_forwarded_or_v2_data_warns(plugin,raw):
    r = call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["success"] and r["message"]["content_visibility"]=="unknown_or_empty"
    assert {"MESSAGE_CONTENT_UNKNOWN_OR_EMPTY","MESSAGE_PROJECTION_PARTIAL"} <= warning_codes(r)


def test_empty_history_warnings_only_affected_ids(plugin):
    r = call(plugin,"list_messages",[msg("3"),msg("6",content="Visible"),msg("7",components=[gallery()])],
             channel_id="2",limit=3)
    by_code={w["code"]:w for w in r["warnings"]}
    assert by_code["MESSAGE_CONTENT_UNKNOWN_OR_EMPTY"]["message_ids"] == ["3"]
    assert by_code["MEDIA_METADATA_ONLY"]["message_ids"] == ["7"]
    assert "guess" in by_code["MESSAGE_CONTENT_UNKNOWN_OR_EMPTY"]["message"]


def test_attachment_reference_local_only(plugin):
    raw=msg(flags=32768,attachments=[{"id":"5","filename":"local.png",**media("local.png")}],
            components=[{"type":13,"file":{"url":"attachment://local.png"},"name":"local.png","size":128},
                        {"type":13,"file":{"url":"attachment://missing.png"}}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    a,b=r["message"]["component_media"]
    assert a["inspection_url"] == media("local.png")["url"]
    assert b["inspection_url"] is None


@pytest.mark.parametrize("url", ["http://cdn.discordapp.com/attachments/x","https://cdn.discordapp.com.evil.invalid/x",
                                  "https://user@cdn.discordapp.com/x","https://cdn.discordapp.com:444/x",
                                  "https://127.0.0.1/x","file:///etc/passwd","https://example.invalid/image.png"])
def test_untrusted_media_url_never_becomes_inspection_url(plugin,url):
    raw=msg(components=[{"type":11,"media":{"url":url,"proxy_url":"https://evil.invalid/x"}}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["message"]["component_media"][0]["inspection_url"] is None


def test_external_source_uses_discord_proxy(plugin):
    proxy="https://images-ext-1.discordapp.net/external/fixture/image.png"
    raw=msg(components=[{"type":11,"media":{"url":"https://external.invalid/img.png","proxy_url":proxy}}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["message"]["component_media"][0]["inspection_url"] == proxy


def test_bounded_component_walk_and_unknown_types(plugin):
    deep=gallery()
    for _ in range(15):deep={"type":17,"components":[deep]}
    raw=msg(components=[deep,{"type":999,"url":"https://external.invalid"}]+[{"type":10,"content":"x"}]*150)
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["message"]["components_partial"] is True
    assert r["message"]["component_count"] <= 100
    assert "MESSAGE_PROJECTION_PARTIAL" in warning_codes(r)


def test_spoiler_inherited_and_no_snapshot_cross_fetch(plugin):
    raw=msg(flags=16384,message_reference={"type":1,"channel_id":"77","message_id":"88"},
            message_snapshots=[{"message":{"components":[{"type":17,"spoiler":True,"components":[gallery()]}]}}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["message"]["message_snapshots"][0]["component_media"][0]["spoiler"] is True
    assert r["message"]["message_reference"]["channel_id"] == "77"

def test_forward_reference_type_without_snapshot_warns(plugin):
    raw=msg(message_reference={"type":1,"message_id":"99","channel_id":"88"})
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["message"]["snapshots_partial"] is True
    assert {"MESSAGE_CONTENT_UNKNOWN_OR_EMPTY","MESSAGE_PROJECTION_PARTIAL","FORWARDED_MESSAGE"} <= warning_codes(r)


def test_missing_component_inspection_url_warns(plugin):
    raw=msg(components=[{"type":11,"media":{"url":"https://external.invalid/image.png"}}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert "MEDIA_INSPECTION_URL_UNAVAILABLE" in warning_codes(r)
    assert r["message"]["component_media"][0]["inspection_url"] is None


def test_gallery_item_bound_is_explicit(plugin):
    raw=msg(components=[{"type":12,"items":[{"media":media()}]*11}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert len(r["message"]["component_media"]) == 10
    assert "MESSAGE_PROJECTION_PARTIAL" in warning_codes(r)


def test_reference_type_does_not_trigger_cross_fetch(plugin):
    raw=msg(message_reference={"type":1,"message_id":"99","channel_id":"88"},
            message_snapshots=[{"message":{"components":[gallery()]}}])
    r=call(plugin,"get_message",raw,channel_id="2",message_id="3")
    assert r["message"]["message_snapshots"][0]["component_media"][0]["kind"]=="gallery"
    assert "FORWARDED_MESSAGE" in warning_codes(r)
