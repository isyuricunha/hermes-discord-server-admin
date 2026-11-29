import json
from unittest.mock import patch

import pytest
from conftest import _load_plugin_module


@pytest.fixture
def plugin(monkeypatch):
    p=_load_plugin_module()
    monkeypatch.setattr(p,"_get_bot_token",lambda:"fixture-token")
    monkeypatch.setattr(p,"_load_config",lambda:{})
    return p


def call(p,action,**args):
    return json.loads(p._channels_handler({"action":action,"channel_id":"2",**args}))


def example():
    return {"title":"Release report","description":"**Ready**","color":0x5865F2,
            "url":"https://example.org/release","timestamp":"2026-11-28T12:00:00Z",
            "fields":[{"name":"Tests","value":"526 passed","inline":True}],
            "author":{"name":"Project","icon_url":"https://example.org/icon.png"},
            "footer":{"text":"Status"},
            "image":{"url":"https://example.org/chart.png"},
            "thumbnail":{"url":"https://example.org/logo.png"}}


def test_embed_only_send(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"3","channel_id":"2"}) as req:
        r=call(plugin,"send_message",embeds=[example()])
    assert r["success"]
    req.assert_called_once_with("POST","/channels/2/messages","fixture-token",
                               {"allowed_mentions":{"parse":[]},"embeds":[example()]})


def test_embed_and_content_preview(plugin):
    with patch.object(plugin,"_discord_request") as req,patch.object(plugin,"_discord_upload_file") as upload:
        r=call(plugin,"send_message",content="hello",embeds=[example()],file_path="fixture.png",dry_run=True)
    assert r["body"]["content"]=="hello" and r["body"]["embeds"]==[example()]
    req.assert_not_called()
    upload.assert_not_called()


def test_embed_only_edit_preserves_content(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"3","channel_id":"2"}) as req:
        assert call(plugin,"edit_message",message_id="3",embeds=[example()])["success"]
    assert req.call_args.args[3]=={"embeds":[example()],"allowed_mentions":{"parse":[]}}


def test_explicit_embed_removal_preserves_content(plugin):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"edit_message",message_id="3",embeds=[],dry_run=True)
    assert r["body"]=={"embeds":[],"allowed_mentions":{"parse":[]}}
    req.assert_not_called()


def test_plain_edit_does_not_remove_embeds(plugin):
    r=call(plugin,"edit_message",message_id="3",content="hello",dry_run=True)
    assert "embeds" not in r["body"]


@pytest.mark.parametrize("embeds",[
    None, {}, [None], [{}], [{"title":"x"}]*11,
    [{"title":"x"*257}], [{"description":"x"*4097}],
    [{"description":"x"*3500},{"description":"y"*2501}],
    [{"fields":[{"name":"n","value":"v"}]*26}],
    [{"fields":[{"name":"n"*257,"value":"v"}]}],
    [{"fields":[{"name":"n","value":"v"*1025}]}],
    [{"fields":[{"name":"n","value":"v","inline":"yes"}]}],
    [{"footer":{"text":"x"*2049}}], [{"author":{"name":"x"*257}}],
    [{"footer":{"icon_url":"https://example.org/a"}}],
    [{"title":"x","color":True}], [{"title":"x","color":-1}],
    [{"title":"x","color":16777216}], [{"title":"x","color":"blue"}],
    [{"title":"x","url":"javascript:alert(1)"}],
    [{"image":{"url":"file:///etc/passwd"}}],
    [{"image":{"url":"https://user:pass@example.org/a"}}],
    [{"image":{"url":"https://example.org/a","proxy_url":"https://example.org/b"}}],
    [{"title":"x","timestamp":"2026-01-01"}],
    [{"title":"x","type":"video"}], [{"title":"x","provider":{}}],
    [{"title":"   "}],
])
def test_invalid_embed_fails_before_network(plugin,embeds):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"send_message",embeds=embeds,content="hello")
    assert "error" in r
    req.assert_not_called()


def test_character_budget_across_embeds(plugin):
    r=call(plugin,"send_message",embeds=[{"description":"x"*4000},{"description":"y"*2000}],dry_run=True)
    assert r["dry_run"]


def test_trimmed_text_matches_discord_limit(plugin):
    r=call(plugin,"send_message",embeds=[{"title":" "+"x"*256+" "}],dry_run=True)
    assert r["dry_run"]


def test_embed_only_forum_starter(plugin):
    r=call(plugin,"create_thread",type="forum",name="report",embeds=[example()],dry_run=True)
    assert r["body"]["message"]=={"embeds":[example()],"allowed_mentions":{"parse":[]}}


def test_embed_only_text_starter(plugin):
    r=call(plugin,"create_thread",type="text",name="report",embeds=[example()],dry_run=True)
    assert r["follow_up"]["body"]=={"embeds":[example()],"allowed_mentions":{"parse":[]}}


def test_unsupported_attachment_reference_is_explicit(plugin):
    r=call(plugin,"send_message",embeds=[{"image":{"url":"attachment://chart.png"}}],dry_run=True)
    assert "error" in r


def test_empty_embed_send_is_not_message(plugin):
    assert "error" in call(plugin,"send_message",embeds=[],dry_run=True)


def test_scope_remains_optional_and_enforced(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_actions":["list_messages"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"send_message",embeds=[example()])
        req.assert_not_called()
