import io
import json
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from conftest import _load_plugin_module

@pytest.fixture
def plugin(monkeypatch):
    p = _load_plugin_module()
    monkeypatch.setattr(p, "_get_bot_token", lambda: "fixture-token")
    monkeypatch.setattr(p, "_load_config", lambda: {})
    return p

def call(p, action, roles=False, **args):
    handler = p._roles_members_handler if roles else p._channels_handler
    return json.loads(handler({"action": action, **args}))



@pytest.mark.parametrize("action,roles,field", [
    ("list_channels",False,"guild_id"), ("delete_message",False,"channel_id"),
    ("delete_message",False,"message_id"), ("delete_webhook",False,"webhook_id"),
    ("remove_channel_permission",False,"target_id"), ("member_info",True,"user_id"),
    ("assign_role",True,"role_id"), ("revoke_invite",True,"invite_code"),
    ("send_message",False,"reply_to_message_id"), ("update_channel",False,"category_id"),
])
def test_round_01_invalid_ids(plugin, action, roles, field):
    args = dict(guild_id="1", channel_id="2", message_id="3", webhook_id="4",
                target_id="5", user_id="6", role_id="7", invite_code="abc", content="hello")
    args[field] = "../messages?limit=100"
    with patch.object(plugin, "_discord_request") as request:
        result = call(plugin, action, roles=roles, **args)
        assert field in result["error"]
        request.assert_not_called()




@pytest.mark.parametrize("roles,action,options", [
    (False,"create_channel",{"guild_id":"1","name":"general"}),
    (True,"create_role",{"guild_id":"1","name":"helper"}),
])
@pytest.mark.parametrize("bad", ["false",0,1,None,[],{}])
def test_round_02_strict_dry_run(plugin, roles, action, options, bad):
    with patch.object(plugin, "_discord_request") as request:
        assert "dry_run" in call(plugin,action,roles=roles,dry_run=bad,**options)["error"]
        request.assert_not_called()




def test_round_03_archive_preview_is_offline(plugin):
    with patch.object(plugin, "_discord_request") as request:
        result = call(plugin,"archive_channel",channel_id="1",archive_category_id="2",dry_run=True)
        assert result["dry_run"] is True
        assert result["requires_current_name"] is True
        assert result["name_prefix"] == "archive-"
        assert result["body"] == {"parent_id":"2"}
        request.assert_not_called()




@pytest.mark.parametrize("options", [
    {"permissions":["unknown_permission"]},{"raw_permissions":-1},
    {"raw_permissions":True},{"raw_permissions":"123"},{"permissions":"view_channel"},
])
def test_round_04_invalid_permission_no_write(plugin, options):
    with patch.object(plugin,"_discord_request") as request:
        assert "error" in call(plugin,"update_role",roles=True,guild_id="1",role_id="2",**options)
        request.assert_not_called()

def test_round_04_empty_permissions_clear_role(plugin):
    result=call(plugin,"update_role",roles=True,guild_id="1",role_id="2",permissions=[],dry_run=True)
    assert result["body"] == {"permissions":"0"}

@pytest.mark.parametrize("options", [{"target_type":"wrong"},{"allow":["view_channel"],"deny":["view_channel"]}])
def test_round_04_overwrite_validation(plugin, options):
    with patch.object(plugin,"_discord_request") as request:
        assert "error" in call(plugin,"set_channel_permission",channel_id="1",target_id="2",**options)
        request.assert_not_called()




def test_round_05_edit_disables_mentions(plugin):
    result=call(plugin,"edit_message",channel_id="1",message_id="2",content="@everyone",dry_run=True)
    assert result["body"]["allowed_mentions"] == {"parse":[]}

def test_round_05_reply_does_not_ping_author(plugin):
    result=call(plugin,"send_message",channel_id="1",content="hello",reply_to_message_id="2",dry_run=True)
    assert result["body"]["allowed_mentions"]["replied_user"] is False




@pytest.mark.parametrize("field,bad",[("mention_user_ids","123"),("mention_role_ids",[123]),("mention_user_ids",["1/2"]),("mention_role_ids",["1"]*101),("mention_user_ids",None)])
def test_round_06_mentions_reject_malformed_lists(plugin,field,bad):
    with patch.object(plugin,"_discord_request") as request:
        assert field in call(plugin,"send_message",channel_id="1",content="hi",**{field:bad})["error"]
        request.assert_not_called()

def test_round_06_mentions_deduplicated(plugin):
    r=call(plugin,"send_message",channel_id="1",content="<@2>",mention_user_ids=["2","2"],dry_run=True)
    assert r["body"]["allowed_mentions"]["users"]==["2"]




@pytest.mark.parametrize("action,roles,field", [
    ("list_channels",False,"guild_id"),("delete_message",False,"message_id"),
    ("member_info",True,"user_id"),("list_messages",False,"channel_id"),
])
def test_round_07_null_id(plugin,action,roles,field):
    args={"guild_id":"1","channel_id":"2","message_id":"3","user_id":"4"}
    args[field]=None
    with patch.object(plugin,"_discord_request") as request:
        assert field in call(plugin,action,roles=roles,**args)["error"]
        request.assert_not_called()




@pytest.mark.parametrize("action,roles,options", [
    ("list_messages",False,{"limit":101}),("list_messages",False,{"limit":0}),
    ("list_audit_log",True,{"limit":-1}),("list_audit_log",True,{"limit":True}),
    ("create_channel",False,{"slowmode_seconds":21601}),("create_channel",False,{"slowmode_seconds":-1}),
    ("create_channel",False,{"nsfw":"false"}),("update_channel",False,{"position":-1}),
    ("create_channel",False,{"bitrate":7999}),("create_channel",False,{"user_limit":10001}),
    ("update_channel",False,{"default_auto_archive_duration":90}),
    ("create_invite",True,{"max_age":604801}),("create_invite",True,{"max_uses":101}),
    ("create_invite",True,{"temporary":"false"}),("create_role",True,{"hoist":"false"}),
    ("ban_member",True,{"delete_message_seconds":-1}),
    ("update_member",True,{"timeout_minutes":40321}),("update_member",True,{"timeout_minutes":-1}),
    ("update_member",True,{"timeout_minutes":float("nan")}),
    ("update_member",True,{"timeout_minutes":True}),
])
def test_round_08_invalid_fields(plugin,action,roles,options):
    with patch.object(plugin,"_discord_request") as request:
        result=call(plugin,action,roles=roles,guild_id="1",channel_id="2",user_id="3",
                    name="test",dry_run=True,**options)
        assert next(iter(options)) in result["error"]
        request.assert_not_called()




@pytest.mark.parametrize("roles,action",[(False,"reorder_channels"),(True,"reorder_roles")])
@pytest.mark.parametrize("positions",[
    [{"id":"1","position":0},{"id":"1","position":1}],[{"id":"a","position":0}],
    [{"id":"1","position":-1}],[{"id":"1","position":True}],
    [{"id":"1"}],[None],[{"id":"1","position":1,"unexpected":True}],
])
def test_round_09_positions(plugin,roles,action,positions):
    with patch.object(plugin,"_discord_request") as request:
        assert "error" in call(plugin,action,roles=roles,guild_id="1",positions=positions,dry_run=True)
        request.assert_not_called()




@pytest.mark.parametrize("color",["not-color","#FFF","#1234567","##123456",-1,16777216,True])
def test_round_10_invalid_colors(plugin,color):
    with patch.object(plugin,"_discord_request") as request:
        assert "color" in call(plugin,"create_role",roles=True,guild_id="1",name="helper",color=color)["error"]
        request.assert_not_called()




@pytest.mark.parametrize("cursor",["before","after","around"])
def test_round_11_message_cursor(plugin,cursor):
    with patch.object(plugin,"_discord_request",return_value=[]) as request:
        assert call(plugin,"list_messages",channel_id="1",limit=10,**{cursor:"2"})["success"]
        assert request.call_args.args[1]==f"/channels/1/messages?limit=10&{cursor}=2"

def test_round_11_mutually_exclusive_cursors(plugin):
    with patch.object(plugin,"_discord_request") as request:
        assert "error" in call(plugin,"list_messages",channel_id="1",before="2",after="3")
        request.assert_not_called()




def test_round_12_stage_limit(plugin):
    r=call(plugin,"create_channel",guild_id="1",name="stage",type="stage",user_limit=10000,dry_run=True)
    assert r["body"]["user_limit"]==10000

def test_round_12_voice_limit(plugin):
    r=call(plugin,"create_channel",guild_id="1",name="voice",type="voice",user_limit=100,dry_run=True)
    assert "user_limit" in r["error"]

def test_round_12_update_stage_limit(plugin):
    assert call(plugin,"update_channel",channel_id="1",user_limit=10000,dry_run=True)["body"]["user_limit"]==10000




@pytest.mark.parametrize("action,roles,opts",[
 ("create_channel",False,{"guild_id":"1","name":""}),
 ("create_category",False,{"guild_id":"1","name":None}),
 ("create_role",True,{"guild_id":"1","name":"x"*101}),
 ("send_message",False,{"channel_id":"1","content":123}),
 ("send_message",False,{"channel_id":"1","file_path":123}),
 ("update_channel",False,{"channel_id":"1","topic":False}),
 ("update_member",True,{"guild_id":"1","user_id":"2","nickname":{}}),
])
def test_round_13_invalid_text_fields(plugin,action,roles,opts):
    with patch.object(plugin,"_discord_request") as request:
        assert "error" in call(plugin,action,roles=roles,**opts)
        request.assert_not_called()

def test_round_13_preserve_formatting(plugin):
    for action in ("send_message","edit_message"):
        r=call(plugin,action,channel_id="1",message_id="2",content="  code\n  ",dry_run=True)
        assert r["body"]["content"]=="  code\n  "




def test_round_14_clear_nickname(plugin):
    r=call(plugin,"update_member",roles=True,guild_id="1",user_id="2",nickname=None,dry_run=True)
    assert r["body"]=={"nick":None}

