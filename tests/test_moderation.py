import json
import time
from unittest.mock import patch
from urllib.parse import quote
import pytest
from conftest import _load_plugin_module

@pytest.fixture
def plugin(monkeypatch):
    p=_load_plugin_module()
    monkeypatch.setattr(p,"_get_bot_token",lambda:"fixture-token")
    monkeypatch.setattr(p,"_load_config",lambda:{})
    return p

def call(p,action,roles=False,**args):
    handler=p._roles_members_handler if roles else p._channels_handler
    return json.loads(handler({"action":action,**args}))

def snowflake(age=0,offset=0):
    return str(((int((time.time()-age)*1000)-1420070400000)<<22)+offset)

def ban(id="2"):
    return {"reason":"spam","user":{"id":id,"username":"fixture","email":"private"}}

def test_ban_listing_is_bounded_and_minimal(plugin):
    with patch.object(plugin,"_discord_request",return_value=[ban()]) as req:
        r=call(plugin,"list_bans",True,guild_id="1",limit=1,after="1")
    assert r["bans"]==[{"user_id":"2","username":"fixture","reason":"spam"}]
    assert r["next_after"]=="2" and "private" not in json.dumps(r)
    req.assert_called_once_with("GET","/guilds/1/bans?limit=1&after=1","fixture-token")

def test_get_ban_checks_identity(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[ban(),ban("9")]):
        assert call(plugin,"get_ban",True,guild_id="1",user_id="2")["success"]
        assert "error" in call(plugin,"get_ban",True,guild_id="1",user_id="2")

def test_unban_has_audit_reason_without_opt_in(plugin):
    with patch.object(plugin,"_discord_request",return_value=None) as req:
        r=call(plugin,"unban_member",True,guild_id="1",user_id="2",reason="appeal")
    assert r["success"]
    req.assert_called_once_with("DELETE","/guilds/1/bans/2","fixture-token",reason="appeal")

def test_unban_preview(plugin):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"unban_member",True,guild_id="1",user_id="2",dry_run=True)
    assert r["dry_run"] and r["method"]=="DELETE"
    req.assert_not_called()

def test_cursors_exclusive(plugin):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"list_bans",True,guild_id="1",before="2",after="3")
        req.assert_not_called()

@pytest.mark.parametrize("action,method,emoji",[("add_reaction","PUT","🙂"),("remove_own_reaction","DELETE","custom:123")])
@pytest.mark.parametrize("dry",[True,False])
def test_reactions_encoded(plugin,action,method,emoji,dry):
    with patch.object(plugin,"_discord_request",return_value=None) as req:
        r=call(plugin,action,channel_id="1",message_id="2",emoji=emoji,dry_run=dry)
    path="/channels/1/messages/2/reactions/"+quote(emoji,safe="")+"/@me"
    if dry:
        assert r["dry_run"] and r["method"]==method and r["path"]==path
        req.assert_not_called()
    else:
        assert r["success"]
        req.assert_called_once_with(method,path,"fixture-token")

@pytest.mark.parametrize("emoji",["","abc","../a","custom:bad","a:1/2","🙂/a","🙂?q","🙂#q","🙂\\n","<:custom:123>"])
def test_invalid_emoji_never_hits_network(plugin,emoji):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"add_reaction",channel_id="1",message_id="2",emoji=emoji)
        req.assert_not_called()

def test_list_reaction_users(plugin):
    with patch.object(plugin,"_discord_request",return_value=[{"id":"3","username":"fixture","email":"private"}]) as req:
        r=call(plugin,"list_reaction_users",channel_id="1",message_id="2",emoji="🙂",limit=1,after="2",reaction_type=1)
    assert r["users"]==[{"user_id":"3"}] and r["next_after"]=="3"
    assert req.call_args.args[1]=="/channels/1/messages/2/reactions/"+quote("🙂",safe="")+"?limit=1&type=1&after=2"

def test_bulk_delete_requires_existing_opt_in_pattern(plugin):
    ids=[snowflake(offset=1),snowflake(offset=2)]
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"bulk_delete_messages",channel_id="1",message_ids=ids)
        assert "explicit opt-in" in r["error"]
        req.assert_not_called()

def test_bulk_delete_preview_is_offline(plugin):
    ids=[snowflake(offset=1),snowflake(offset=2)]
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"bulk_delete_messages",channel_id="1",message_ids=ids,reason="cleanup",dry_run=True)
    assert r["dry_run"] and r["body"]=={"messages":ids}
    assert r["headers"]=={"X-Audit-Log-Reason":"cleanup"}
    req.assert_not_called()

@pytest.mark.parametrize("ids",[["1","2"],["2","2"],["bad","2"],[],["2"]])
def test_bulk_delete_invalid_ids_or_age(plugin,ids):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"bulk_delete_messages",channel_id="1",message_ids=ids,dry_run=True)
        req.assert_not_called()

def test_bulk_delete_explicit_ids_only(plugin):
    ids=[snowflake(offset=1),snowflake(offset=2)]
    with patch.object(plugin,"_load_config",return_value={"destructive_actions":["bulk_delete_messages"]}),patch.object(plugin,"_discord_request",side_effect=[{"id":"1","guild_id":"9","type":0},None]) as req:
        r=call(plugin,"bulk_delete_messages",channel_id="1",message_ids=ids)
    assert r["success"] and r["submitted_message_ids"]==ids and "deleted_count" not in r
    assert req.call_args.args[:4]==("POST","/channels/1/messages/bulk-delete","fixture-token",{"messages":ids})

def test_bulk_delete_uncertain_write(plugin):
    ids=[snowflake(offset=1),snowflake(offset=2)]
    with patch.object(plugin,"_load_config",return_value={"destructive_actions":["bulk_delete_messages"]}),patch.object(plugin,"_discord_request",side_effect=[{"id":"1","guild_id":"9","type":0},TimeoutError("private")]):
        r=call(plugin,"bulk_delete_messages",channel_id="1",message_ids=ids)
    assert r["retry_safe"] is False and "private" not in json.dumps(r)

def test_scope_enforces_guild_and_channel_moderation(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["2"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"list_bans",True,guild_id="1")
        assert "error" in call(plugin,"add_reaction",channel_id="3",message_id="2",emoji="🙂")
        req.assert_not_called()
