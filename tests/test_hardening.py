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




def http_error(delay=None,body=b"{}",status=429):
    headers=Message()
    if delay is not None: headers["Retry-After"]=str(delay)
    return HTTPError("https://discord.com/api/v10/channels/1/messages",status,"error",headers,io.BytesIO(body))

class Response(io.BytesIO):
    status=200

@pytest.mark.parametrize("header,body,expected",[
 (None,b'{"retry_after":0.5}',0.5),
 ("0.1",b'{"retry_after":0.5}',0.5),
 ("NaN",b'{"retry_after":0.25}',0.25),
])
def test_round_15_valid_delays(plugin,header,body,expected):
    with patch.object(plugin,"_urlopen",side_effect=[http_error(header,body),Response(b'{"ok":true}')]) as net, patch.object(plugin.time,"sleep") as sleep:
        assert plugin._discord_request("GET","/channels/1","fixture-token")=={"ok":True}
        sleep.assert_called_once_with(expected)
        assert net.call_count==2

@pytest.mark.parametrize("header,body,delay",[
 ("65",b'{}',65.0),(None,b'{"retry_after":1337}',1337.0),
 ("-1",b'{}',None),("inf",b'{}',None),("invalid",b'{}',None),
])
def test_round_15_never_retry_early(plugin,header,body,delay):
    with patch.object(plugin,"_urlopen",side_effect=http_error(header,body)) as net, patch.object(plugin.time,"sleep") as sleep:
        with pytest.raises(plugin.DiscordAPIError) as err:
            plugin._discord_request("GET","/channels/1","fixture-token")
        assert err.value.retry_after==delay
        net.assert_called_once()
        sleep.assert_not_called()

def test_round_15_upload_retry(plugin,tmp_path):
    file=tmp_path/"example.txt"
    file.write_bytes(b"hello")
    with patch.object(plugin,"_urlopen",side_effect=[http_error("0"),Response(b'{"id":"2"}')]) as net, patch.object(plugin.time,"sleep"):
        assert plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(file))=={"id":"2"}
        assert net.call_count==2
        assert net.call_args_list[0].args[0].data==net.call_args_list[1].args[0].data




def test_round_16_filename_control_characters(plugin,tmp_path):
    file=tmp_path/"bad\r\nheader.txt"
    file.write_bytes(b"hello")
    with patch.object(plugin,"_urlopen") as net:
        with pytest.raises(ValueError,match="filename"):
            plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(file))
        net.assert_not_called()

def test_round_16_quote_in_filename(plugin,tmp_path):
    file=tmp_path/'report"draft.txt'
    file.write_bytes(b"hello")
    with patch.object(plugin,"_urlopen",return_value=Response(b'{"id":"2"}')) as net:
        plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(file))
        assert b'filename="report\\"draft.txt"' in net.call_args.args[0].data

def test_round_16_bounded_read_even_if_metadata_changes(plugin,tmp_path,monkeypatch):
    file=tmp_path/"growing.txt"
    file.write_bytes(b"x"*11)
    monkeypatch.setattr(plugin,"_MAX_UPLOAD_BYTES",10)
    original=plugin.os.fstat
    def old_metadata(fd):
        from types import SimpleNamespace
        return SimpleNamespace(st_mode=original(fd).st_mode,st_size=1)
    with patch.object(plugin.os,"fstat",side_effect=old_metadata), patch.object(plugin.os.path,"getsize",return_value=1), patch.object(plugin,"_urlopen") as net:
        with pytest.raises(ValueError,match="exceeds"):
            plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(file))
        net.assert_not_called()




def test_round_17_redirects_denied(plugin):
    req=plugin.urllib.request.Request("https://discord.com/api/v10/channels/1",headers={"Authorization":"Bot fixture-token"})
    handler=getattr(plugin,"_RejectRedirect",plugin.urllib.request.HTTPRedirectHandler)()
    for code in (301,302,303,307,308):
        assert handler.redirect_request(req,None,code,"redirect",{},"https://example.invalid/collect") is None




@pytest.mark.parametrize("roles,action,args",[
 (False,"list_messages",{"channel_id":"1"}),(True,"list_roles",{"guild_id":"1"}),
])
@pytest.mark.parametrize("status",[400,403,500])
def test_round_18_api_error_does_not_echo_body(plugin,roles,action,args,status):
    with patch.object(plugin,"_discord_request",side_effect=plugin.DiscordAPIError(status,'{"code":50013,"message":"fixture-secret-body"}')):
        r=call(plugin,action,roles=roles,**args)
        assert "fixture-secret-body" not in json.dumps(r)
        assert r["http_status"]==status
        assert r["discord_code"]==50013

def test_round_18_transport_error_not_echoed(plugin):
    with patch.object(plugin,"_discord_request",side_effect=OSError("fixture-secret-path")):
        r=call(plugin,"list_channels",guild_id="1")
        assert "fixture-secret-path" not in json.dumps(r)
        assert "error" in r




@pytest.mark.parametrize("roles",[False,True])
def test_round_19_external_value_error_not_echoed(plugin,roles):
    with patch.object(plugin,"_discord_request",side_effect=ValueError("fixture-secret-value")):
        result=call(plugin,"list_roles" if roles else "list_channels",roles=roles,guild_id="1")
        assert "fixture-secret-value" not in json.dumps(result)
        assert "error" in result

@pytest.mark.parametrize("bad",[None,[],42,"action"])
def test_round_19_malformed_argument_object(plugin,bad):
    for handler in (plugin._channels_handler,plugin._roles_members_handler):
        assert "error" in json.loads(handler(bad))




def test_round_20_reason_preview(plugin):
    result=call(plugin,"assign_role",roles=True,guild_id="1",role_id="2",user_id="3",reason="Revisão / ação",dry_run=True)
    assert result["headers"]["X-Audit-Log-Reason"]=="Revis%C3%A3o%20%2F%20a%C3%A7%C3%A3o"

def test_round_20_reason_on_wire(plugin):
    with patch.object(plugin,"_urlopen",return_value=Response(b'{}')) as net:
        result=call(plugin,"assign_role",roles=True,guild_id="1",role_id="2",user_id="3",reason="Approved action")
        assert result["success"]
        assert net.call_args.args[0].get_header("X-audit-log-reason")=="Approved%20action"

@pytest.mark.parametrize("reason",["",42,"x"*513])
def test_round_20_bad_reason(plugin,reason):
    with patch.object(plugin,"_discord_request") as req:
        assert "reason" in call(plugin,"assign_role",roles=True,guild_id="1",role_id="2",user_id="3",reason=reason)["error"]
        req.assert_not_called()




@pytest.mark.parametrize("name,bit",[("manage_nicknames",27),("manage_threads",34),("create_public_threads",35),("create_private_threads",36),("moderate_members",40),("pin_messages",51),("bypass_slowmode",52)])
def test_round_21_documented_permission_bits(plugin,name,bit):
    result=call(plugin,"update_role",roles=True,guild_id="1",role_id="2",permissions=[name],dry_run=True)
    assert result["body"]["permissions"]==str(1<<bit)




@pytest.mark.parametrize("kind",["text","forum","media"])
def test_round_22_thread_options(plugin,kind):
    result=call(plugin,"create_thread",channel_id="1",name="example",type=kind,content="hello",auto_archive_duration=1440,slowmode_seconds=10,dry_run=True)
    assert result["body"]["auto_archive_duration"]==1440
    assert result["body"]["rate_limit_per_user"]==10

def test_round_22_invalid_autoarchive(plugin):
    with patch.object(plugin,"_discord_request") as req:
        assert "auto_archive_duration" in call(plugin,"create_thread",channel_id="1",name="example",type="text",auto_archive_duration=5)["error"]
        req.assert_not_called()




def test_round_23_nonce_is_enforced(plugin):
    result=call(plugin,"send_message",channel_id="1",content="hello",nonce="operation-123",dry_run=True)
    assert result["body"]["nonce"]=="operation-123"
    assert result["body"]["enforce_nonce"] is True

@pytest.mark.parametrize("nonce",["",42,"x"*26])
def test_round_23_invalid_nonce(plugin,nonce):
    with patch.object(plugin,"_discord_request") as req:
        assert "nonce" in call(plugin,"send_message",channel_id="1",content="hello",nonce=nonce)["error"]
        req.assert_not_called()




@pytest.mark.parametrize("response",[None,{},{"id":None},{"id":"bad"},{"id":"2","channel_id":"3"}])
def test_round_24_invalid_send_receipt(plugin,response):
    with patch.object(plugin,"_discord_request",return_value=response):
        result=call(plugin,"send_message",channel_id="1",content="hello")
        assert result["retry_safe"] is False
        assert "success" not in result

def test_round_24_mismatched_edit_receipt(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"3","channel_id":"1"}):
        result=call(plugin,"edit_message",channel_id="1",message_id="2",content="hello")
        assert result["retry_safe"] is False

def test_round_24_ambiguous_send_timeout(plugin):
    with patch.object(plugin,"_discord_request",side_effect=TimeoutError("fixture-timeout")) as req:
        result=call(plugin,"send_message",channel_id="1",content="hello")
        assert result["retry_safe"] is False
        req.assert_called_once()




def test_round_25_message_identity(plugin):
    message={"id":"2","author":{"id":"3","username":"helper"},"content":"hello","timestamp":"2026-01-01T00:00:00Z","edited_timestamp":"2026-01-01T00:01:00Z"}
    with patch.object(plugin,"_discord_request",return_value=[message]):
        entry=call(plugin,"list_messages",channel_id="1")["messages"][0]
        assert entry["author_id"]=="3"
        assert entry["edited_timestamp"]==message["edited_timestamp"]
        assert entry["author"]=="helper"




def test_round_26_upload_roots_allow_only_configured_paths(plugin,tmp_path,monkeypatch):
    root=tmp_path/"allowed"
    root.mkdir()
    inside=root/"report.txt"
    inside.write_text("report")
    outside=tmp_path/"outside.txt"
    outside.write_text("private")
    monkeypatch.setattr(plugin,"_load_config",lambda:{"upload_roots":[str(root)]})
    with patch.object(plugin,"_urlopen",return_value=Response(b'{"id":"2"}')) as net:
        assert plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(inside))["id"]=="2"
        with pytest.raises(ValueError,match="upload_roots"):
            plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(outside))
        net.assert_called_once()

def test_round_26_symlink_outside_allowed_directory(plugin,tmp_path,monkeypatch):
    root=tmp_path/"allowed"
    root.mkdir()
    outside=tmp_path/"outside.txt"
    outside.write_text("private")
    link=root/"link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links unavailable")
    monkeypatch.setattr(plugin,"_load_config",lambda:{"upload_roots":[str(root)]})
    with patch.object(plugin,"_urlopen") as net:
        with pytest.raises(ValueError,match="upload_roots"):
            plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(link))
        net.assert_not_called()

@pytest.mark.parametrize("roots",[[],None,"/tmp",[42]])
def test_round_26_invalid_or_empty_roots_deny_upload(plugin,tmp_path,monkeypatch,roots):
    file=tmp_path/"report.txt"
    file.write_text("report")
    monkeypatch.setattr(plugin,"_load_config",lambda:{"upload_roots":roots})
    with patch.object(plugin,"_urlopen") as net:
        with pytest.raises(ValueError,match="upload_roots"):
            plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(file))
        net.assert_not_called()




def test_round_27_user_agent(plugin,tmp_path):
    from pathlib import Path
    import re
    manifest=Path(plugin.__file__).with_name("plugin.yaml").read_text()
    version=re.search(r"(?m)^version: (.+)$",manifest).group(1)
    expected=f"DiscordBot (https://github.com/isyuricunha/hermes-discord-server-admin, {version})"
    file=tmp_path/"example.txt"
    file.write_text("hello")
    with patch.object(plugin,"_urlopen",side_effect=[Response(b'{}'),Response(b'{}')]) as net:
        plugin._discord_request("GET","/channels/1","fixture-token")
        plugin._discord_upload_file("POST","/channels/1/messages","fixture-token",{},str(file))
        assert all(c.args[0].get_header("User-agent")==expected for c in net.call_args_list)




_CHANNEL_DRY_RUNS = {
    "create_category": {"guild_id":"1","name":"test"},
    "create_channel": {"guild_id":"1","name":"test"},
    "update_channel": {"channel_id":"1","topic":"test"},
    "reorder_channels": {"guild_id":"1","positions":[{"id":"2","position":0}]},
    "create_webhook": {"channel_id":"1","name":"test"},
    "delete_webhook": {"webhook_id":"1"},
    "archive_channel": {"channel_id":"1"},
    "delete_channel": {"channel_id":"1"},
    "set_channel_permission": {"channel_id":"1","target_id":"2","allow":["view_channel"]},
    "remove_channel_permission": {"channel_id":"1","target_id":"2"},
    "send_message": {"channel_id":"1","file_path":"not-read-in-dry-run.txt"},
    "edit_message": {"channel_id":"1","message_id":"2","content":"test"},
    "delete_message": {"channel_id":"1","message_id":"2"},
    "bulk_delete_messages": {"channel_id":"1","message_ids":[str(((int(__import__("time").time()*1000)-1420070400000)<<22)+i) for i in (1,2)]},
    "add_reaction": {"channel_id":"1","message_id":"2","emoji":"🙂"},
    "remove_own_reaction": {"channel_id":"1","message_id":"2","emoji":"🙂"},
    "remove_user_reaction": {"channel_id":"1","message_id":"2","emoji":"🙂","user_id":"3"},
    "create_thread": {"channel_id":"1","type":"text","name":"test"},
    "update_thread": {"channel_id":"1","archived":True},
    "create_forum_tag": {"channel_id":"1","tag_name":"news"},
    "update_forum_tag": {"channel_id":"1","tag_id":"2","tag_name":"news"},
    "delete_forum_tag": {"channel_id":"1","tag_id":"2"},
    "update_forum": {"channel_id":"1","requires_tag":True},
    "set_post_tags": {"channel_id":"1","applied_tags":["2"]},
    "join_thread": {"channel_id":"1"},
    "leave_thread": {"channel_id":"1"},
    "add_thread_member": {"channel_id":"1","user_id":"2"},
    "remove_thread_member": {"channel_id":"1","user_id":"2"},
}
_ROLE_DRY_RUNS = {
    "reorder_roles": {"guild_id":"1","positions":[{"id":"2","position":0}]},
    "create_invite": {"channel_id":"1"},
    "revoke_invite": {"invite_code":"example"},
    "create_role": {"guild_id":"1","name":"test"},
    "update_role": {"guild_id":"1","role_id":"2","name":"test"},
    "delete_role": {"guild_id":"1","role_id":"2"},
    "assign_role": {"guild_id":"1","role_id":"2","user_id":"3"},
    "remove_role": {"guild_id":"1","role_id":"2","user_id":"3"},
    "update_member": {"guild_id":"1","user_id":"2","nickname":"test"},
    "kick_member": {"guild_id":"1","user_id":"2"},
    "ban_member": {"guild_id":"1","user_id":"2"},
    "unban_member": {"guild_id":"1","user_id":"2"},
    "apply_server_structure": {"guild_id":"1","desired_structure":{"version":1},"plan_id":"a"*64},
    "create_automod_rule": {"guild_id":"1","name":"filter","trigger_type":3,"automod_actions":[{"type":1}]},
    "update_automod_rule": {"guild_id":"1","rule_id":"2","enabled":False},
    "delete_automod_rule": {"guild_id":"1","rule_id":"2"},
    "create_scheduled_event": {"guild_id":"1","name":"event","entity_type":2,"channel_id":"2","scheduled_start_time":"2030-01-01T12:00:00Z"},
    "update_scheduled_event": {"guild_id":"1","event_id":"2","status":4},
    "delete_scheduled_event": {"guild_id":"1","event_id":"2"},
}

@pytest.mark.parametrize("roles,action,options",[
    (roles, action, options)
    for roles, group in ((False,_CHANNEL_DRY_RUNS),(True,_ROLE_DRY_RUNS))
    for action, options in group.items()
])
def test_round_28_all_mutations_preview_without_network_or_file_reads(plugin,roles,action,options):
    with patch.object(plugin,"_discord_request") as req, patch.object(plugin,"_discord_upload_file") as upload, patch.object(plugin,"_urlopen") as net:
        result=call(plugin,action,roles=roles,dry_run=True,**options)
        assert result["dry_run"] is True
        if action == "apply_server_structure":
            assert result["composite"] is True and result["requires_live_plan_validation"] is True
            assert "method" not in result and "path" not in result
        else:
            assert result["method"] in {"POST","PATCH","PUT","DELETE"}
            assert result["path"].startswith("/")
        req.assert_not_called()
        upload.assert_not_called()
        net.assert_not_called()

def test_round_28_mutation_matrix_covers_schema(plugin):
    channels=set(plugin._CHANNELS_SCHEMA["parameters"]["properties"]["action"]["enum"])
    roles=set(plugin._ROLES_MEMBERS_SCHEMA["parameters"]["properties"]["action"]["enum"])
    assert set(_CHANNEL_DRY_RUNS) == channels-{"list_channels","list_categories","list_channel_permissions","get_channel","list_webhooks","list_messages","get_message","list_active_threads","list_archived_threads","list_thread_members","list_forum_tags","list_reaction_users"}
    assert set(_ROLE_DRY_RUNS) == roles-{"list_guilds","get_guild","list_roles","member_info","list_invites","list_audit_log","inspect_permissions","inspect_hierarchy","inspect_capabilities","list_automod_rules","get_automod_rule","list_scheduled_events","get_scheduled_event","list_event_users","list_bans","get_ban","audit_server_security","analyze_server","export_server_structure","plan_server_structure"}


@pytest.mark.parametrize("status",[None,500,502])
def test_edit_message_uncertain_response_requires_readback(plugin,status):
    failure=TimeoutError("private-fixture") if status is None else plugin.DiscordAPIError(status,"private-fixture")
    with patch.object(plugin,"_discord_request",side_effect=failure) as req:
        result=call(plugin,"edit_message",channel_id="1",message_id="2",content="hello")
    assert result["retry_safe"] is False
    assert "success" not in result and "private-fixture" not in result["error"]
    assert result["message_id"]=="2" and result["channel_id"]=="1"
    if status is not None:
        assert result["http_status"]==status
    req.assert_called_once()


def test_edit_message_definitive_error_is_not_uncertain(plugin):
    with patch.object(plugin,"_discord_request",side_effect=plugin.DiscordAPIError(403,'{"code":50013}')):
        result=call(plugin,"edit_message",channel_id="1",message_id="2",content="hello")
    assert result["http_status"]==403 and result["discord_code"]==50013
    assert "retry_safe" not in result
