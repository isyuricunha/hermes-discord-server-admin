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

OVERWRITES=[{"id":"1","type":0,"allow":"0","deny":"1024"},{"id":"9","type":1,"allow":"1024","deny":"0"}]

def channel(id="2",**kw):
    return {"id":id,"guild_id":"1","type":0,"name":"private-test","parent_id":None,
            "topic":"Fixture", "position":8,"nsfw":False,"rate_limit_per_user":3,
            "permission_overwrites":OVERWRITES,**kw}

def call(p,action,**args):
    class Context:
        def register_tool(self,**kw):
            if kw["name"]=="discord_channels":self.handler=kw["handler"]
    ctx=Context();p.register(ctx)
    return json.loads(ctx.handler({"action":action,**args}))

@pytest.mark.parametrize("status,code",[(404,10003),(403,50001)])
def test_unavailable_delete_target_does_not_open_gate(plugin,status,code):
    with patch.object(plugin,"_discord_request",side_effect=plugin.DiscordAPIError(status,json.dumps({"code":code}))) as net,patch.object(plugin,"request_native_approval") as gate:
        result=call(plugin,"delete_channel",channel_id="2")
    assert result["http_status"]==status and result["discord_code"]==code
    assert result["executed"] is False and result["approval_outcome"]=="not_requested"
    gate.assert_not_called()
    net.assert_called_once_with("GET","/channels/2","fixture-token")

def test_unverified_target_does_not_open_gate(plugin):
    with patch.object(plugin,"_discord_request",return_value=channel(id="3")) as net,patch.object(plugin,"request_native_approval") as gate:
        result=call(plugin,"delete_channel",channel_id="2")
    assert "error" in result
    gate.assert_not_called()
    assert all(c.args[0]=="GET" for c in net.call_args_list)

def test_capture_and_create_with_permissions_atomically(plugin):
    original=channel()
    recreated=channel(id="3")
    with patch.object(plugin,"_discord_request",side_effect=[original,recreated,recreated]) as net:
        snapshot=call(plugin,"get_channel",channel_id="2")["recreate_args"]
        assert snapshot["permission_overwrites"]==OVERWRITES
        assert snapshot["guild_id"]=="1" and snapshot["category_id"] is None
        assert snapshot["slowmode_seconds"]==3 and snapshot["topic"]=="Fixture"
        result=call(plugin,**snapshot)
    assert result["success"] and result["permission_overwrites_verified"]
    assert net.call_args_list[1].args[0:2]==("POST","/guilds/1/channels")
    assert net.call_args_list[1].args[3]["permission_overwrites"]==OVERWRITES
    assert [c.args[0] for c in net.call_args_list]==["GET","POST","GET"]

def test_delete_returns_point_in_time_recreation_arguments(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[channel(),None]) as net,patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(True,"approved")):
        result=call(plugin,"delete_channel",channel_id="2")
    assert result["success"] and result["recreate_args"]["permission_overwrites"]==OVERWRITES
    assert [c.args[0] for c in net.call_args_list]==["GET","DELETE"]

def test_missing_overwrites_are_not_inferred_to_be_public(plugin):
    row=channel();row.pop("permission_overwrites")
    with patch.object(plugin,"_discord_request",return_value=row):
        result=call(plugin,"get_channel",channel_id="2")
    assert result["success"] and result["recreate_args"] is None

@pytest.mark.parametrize("overwrites",[
    None,{},[{"id":"1","type":True,"allow":"0","deny":"0"}],
    [{"id":"1","type":0,"allow":"1024","deny":"1024"}],
    [{"id":"1","type":0,"allow":"-1","deny":"0"}],
    [{"id":"1","type":0,"allow":0,"deny":"0"}],
    [{"id":"1","type":0,"allow":"0","deny":"0","extra":True}],
    [OVERWRITES[0],OVERWRITES[0]],
])
def test_invalid_overwrites_are_rejected_offline(plugin,overwrites):
    with patch.object(plugin,"_discord_request") as net,patch.object(plugin,"request_native_approval") as gate:
        assert "error" in call(plugin,"create_channel",guild_id="1",name="private",permission_overwrites=overwrites,dry_run=True)
        net.assert_not_called();gate.assert_not_called()

def test_scope_cannot_be_bypassed_by_creation_overwrites(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_actions":["create_channel"]}}),patch.object(plugin,"_discord_request") as net:
        assert "error" in call(plugin,"create_channel",guild_id="1",name="private",permission_overwrites=OVERWRITES)
        net.assert_not_called()

def test_explicit_elevated_overwrite_uses_native_gate(plugin):
    with patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(False,"denied")) as gate,patch.object(plugin,"_discord_request") as net:
        result=call(plugin,"create_channel",guild_id="1",name="private",permission_overwrites=[{"id":"1","type":0,"allow":"16","deny":"0"}])
    assert result["approval_outcome"]=="denied"
    gate.assert_called_once();net.assert_not_called()

def test_creation_readback_mismatch_is_not_success_or_retried(plugin):
    row=channel(id="3");bad=channel(id="3",permission_overwrites=[])
    with patch.object(plugin,"_discord_request",side_effect=[row,bad]) as net:
        result=call(plugin,"create_channel",guild_id="1",name="private-test",permission_overwrites=OVERWRITES)
    assert result["retry_safe"] is False and result["channel_id"]=="3" and "success" not in result
    assert net.call_count==2

def test_explicit_empty_overwrites_are_not_omitted(plugin):
    with patch.object(plugin,"_discord_request") as net:
        result=call(plugin,"create_channel",guild_id="1",name="public",permission_overwrites=[],dry_run=True)
    assert result["body"]["permission_overwrites"]==[]
    net.assert_not_called()

def test_overwrite_argument_is_not_silently_ignored_on_update(plugin):
    with patch.object(plugin,"_discord_request") as net:
        assert "error" in call(plugin,"update_channel",channel_id="2",name="private",permission_overwrites=OVERWRITES)
    net.assert_not_called()


def test_recreation_parent_mismatch_preserves_created_id(plugin):
    row=channel(id="3")
    bad=channel(id="3",parent_id="4")
    with patch.object(plugin,"_discord_request",side_effect=[row,bad]) as net:
        result=call(plugin,"create_channel",guild_id="1",name="private-test",category_id=None,permission_overwrites=OVERWRITES)
    assert result["retry_safe"] is False and result["channel_id"]=="3"
    assert net.call_count==2


def test_recreation_snapshot_does_not_claim_thread_support(plugin):
    with patch.object(plugin,"_discord_request",return_value=channel(type=11)):
        result=call(plugin,"get_channel",channel_id="2")
    assert result["success"] and result["recreate_args"] is None


def test_unknown_create_response_is_not_retried(plugin):
    with patch.object(plugin,"_discord_request",side_effect=TimeoutError("private-fixture")) as net:
        result=call(plugin,"create_channel",guild_id="1",name="private-test",permission_overwrites=OVERWRITES)
    assert result["retry_safe"] is False and "private-fixture" not in result["error"]
    net.assert_called_once()


def test_explicit_overwrites_are_verified_for_category(plugin):
    row=channel(id="3",type=4)
    with patch.object(plugin,"_discord_request",side_effect=[row,row]) as net:
        result=call(plugin,"create_category",guild_id="1",name="private-test",permission_overwrites=OVERWRITES)
    assert result["success"] and result["permission_overwrites_verified"]
    assert net.call_args_list[0].args[3]["type"]==4
    assert net.call_args_list[0].args[3]["permission_overwrites"]==OVERWRITES


def test_different_guild_target_does_not_prompt(plugin):
    with patch.object(plugin,"_discord_request",return_value=channel()) as net,patch.object(plugin,"request_native_approval") as gate:
        assert "error" in call(plugin,"delete_channel",channel_id="2",guild_id="3")
    gate.assert_not_called()
    net.assert_called_once()


def test_missing_overwrite_data_is_not_silently_treated_as_empty(plugin):
    row=channel(id="3");row.pop("permission_overwrites")
    with patch.object(plugin,"_discord_request",side_effect=[row,row]):
        result=call(plugin,"create_channel",guild_id="1",name="private-test",permission_overwrites=[])
    assert result["retry_safe"] is False and result["permission_overwrites_verified"] is False
