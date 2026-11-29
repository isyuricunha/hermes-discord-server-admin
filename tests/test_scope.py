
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


def call(p, action, roles=False, **kwargs):
    handler = p._roles_members_handler if roles else p._channels_handler
    return json.loads(handler({"action": action, **kwargs}))


def config(p, **scope):
    return patch.object(p, "_load_config", return_value={"scope": scope,
        "destructive_actions": ["delete_channel", "delete_role", "ban_member", "kick_member"]})


def channel(id="2", guild="1", kind=0):
    return {"id": id, "guild_id": guild, "type": kind, "name": "fixture"}


@pytest.mark.parametrize("scope", [
    {"allowed_guild_ids": "1"}, {"allowed_channel_ids": [2]},
    {"allowed_actions": ["not_an_action"]}, {"unknown": []},
    {"allowed_guild_ids": ["01"]}, {"allowed_channel_ids": None},
])
def test_invalid_policy_fails_closed(plugin, scope):
    with config(plugin, **scope), patch.object(plugin, "_discord_request") as req:
        result = call(plugin, "list_channels", guild_id="1")
        assert "error" in result
        req.assert_not_called()


@pytest.mark.parametrize("scope", [{"allowed_actions":[]}, {"allowed_guild_ids":[]},
                                  {"allowed_channel_ids":[]}])
def test_empty_allowlist_denies_access(plugin, scope):
    with config(plugin, **scope), patch.object(plugin, "_discord_request") as req:
        assert "error" in call(plugin,"list_channels",guild_id="1")
        req.assert_not_called()


def test_action_policy_blocks_preview_as_well_as_execution(plugin):
    with config(plugin, allowed_actions=["list_messages"]), patch.object(plugin,"_discord_request") as req:
        for dry in (True,False):
            assert "error" in call(plugin,"send_message",channel_id="2",content="hello",dry_run=dry)
        req.assert_not_called()


def test_guild_scope_uses_actual_channel_not_claim(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request",return_value=channel(guild="9")) as req:
        result=call(plugin,"send_message",channel_id="2",guild_id="1",content="hello")
        assert "error" in result
        req.assert_called_once_with("GET","/channels/2","fixture-token")


def test_allowed_channel_message(plugin):
    with config(plugin,allowed_guild_ids=["1"],allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request",side_effect=[channel(),{"id":"3","channel_id":"2"}]) as req:
        assert call(plugin,"send_message",channel_id="2",content="hello")["success"]
        assert [x.args[:2] for x in req.call_args_list]==[("GET","/channels/2"),("POST","/channels/2/messages")]


def test_channel_allowlist_checks_before_network(plugin):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"get_channel",channel_id="9")
        req.assert_not_called()


@pytest.mark.parametrize("action,roles,args", [
    ("list_channels",False,{"guild_id":"1"}),
    ("create_channel",False,{"guild_id":"1","name":"new"}),
    ("reorder_channels",False,{"guild_id":"1","positions":[{"id":"2","position":1}]}),
    ("create_thread",False,{"channel_id":"2","type":"text","name":"new"}),
    ("list_roles",True,{"guild_id":"1"}),
    ("assign_role",True,{"guild_id":"1","user_id":"3","role_id":"4"}),
    ("inspect_permissions",True,{"guild_id":"1"}),
])
def test_channel_scope_blocks_wider_operations(plugin,action,roles,args):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,action,roles=roles,**args)
        req.assert_not_called()


def test_channel_scope_prevents_move_to_unlisted_destination(plugin):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"update_channel",channel_id="2",category_id="3")
        req.assert_not_called()


@pytest.mark.parametrize("action,args", [
    ("update_channel",{"channel_id":"2","category_id":"3"}),
    ("archive_channel",{"channel_id":"2","archive_category_id":"3"}),
    ("create_channel",{"guild_id":"1","name":"new","category_id":"3"}),
])
def test_destination_must_belong_to_same_guild(plugin,action,args):
    def read(method,path,token,*body):
        assert method=="GET"
        return channel("3","9",4) if path.endswith("/3") else channel()
    with config(plugin,allowed_guild_ids=["1","9"]), patch.object(plugin,"_discord_request",side_effect=read) as req:
        assert "error" in call(plugin,action,**args)
        assert all(x.args[0]=="GET" for x in req.call_args_list)


def test_webhook_uses_authoritative_channel(plugin):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request",return_value={"id":"5","channel_id":"9","guild_id":"1"}) as req:
        assert "error" in call(plugin,"delete_webhook",webhook_id="5",channel_id="2")
        req.assert_called_once_with("GET","/webhooks/5","fixture-token")


def test_invite_uses_authoritative_channel(plugin):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request",side_effect=[{"code":"abc","guild":{"id":"1"},"channel":{"id":"2"}},channel(),None]) as req:
        assert call(plugin,"revoke_invite",roles=True,invite_code="abc")["success"]
        assert [x.args[:2] for x in req.call_args_list]==[("GET","/invites/abc"),("GET","/channels/2"),("DELETE","/invites/abc")]


def test_mismatched_resource_receipt_fails_closed(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request",return_value=channel("9")) as req:
        assert "error" in call(plugin,"list_messages",channel_id="2")
        req.assert_called_once()


def test_dry_run_stays_offline_and_is_not_authorized(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request") as req:
        result=call(plugin,"send_message",channel_id="2",content="hello",dry_run=True)
        assert result["dry_run"] is True
        assert result["scope_verified"] is False
        req.assert_not_called()


def test_dry_run_cannot_bypass_read_scope(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request",return_value=channel(guild="9")) as req:
        assert "error" in call(plugin,"list_messages",channel_id="2",dry_run=True)
        req.assert_called_once_with("GET","/channels/2","fixture-token")


def test_guild_scope_rejects_unlisted_guild_before_network(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"assign_role",roles=True,guild_id="9",user_id="2",role_id="3")
        req.assert_not_called()


def test_inspect_permissions_cannot_use_extra_channel_to_bypass_scope(plugin):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"assign_role",roles=True,guild_id="1",channel_id="2",user_id="3",role_id="4")
        req.assert_not_called()


def test_policy_lookup_failure_fails_closed(plugin):
    with patch.object(plugin,"_load_config",side_effect=RuntimeError("fixture-private-error")), patch.object(plugin,"_discord_request") as req:
        result=call(plugin,"send_message",channel_id="2",content="hello")
        assert "error" in result
        assert "fixture-private-error" not in json.dumps(result)
        req.assert_not_called()


def test_policy_classifies_all_published_actions(plugin):
    declared = set(plugin._CHANNELS_SCHEMA["parameters"]["properties"]["action"]["enum"])
    declared |= set(plugin._ROLES_MEMBERS_SCHEMA["parameters"]["properties"]["action"]["enum"])
    assert plugin.SCOPED_ACTIONS == declared


@pytest.mark.parametrize("action,args", [
    ("delete_channel", {"channel_id":"2"}),
    ("set_channel_permission", {"channel_id":"2","target_id":"3","allow":["view_channel"]}),
    ("remove_channel_permission", {"channel_id":"2","target_id":"3"}),
    ("update_channel", {"channel_id":"2","position":0}),
])
@pytest.mark.parametrize("dry_run", [True,False])
def test_channel_scope_blocks_inherited_or_wider_changes(plugin,action,args,dry_run):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request") as req:
        result=call(plugin,action,dry_run=dry_run,**args)
        assert "error" in result
        req.assert_not_called()


@pytest.mark.parametrize("action,args", [
    ("update_channel", {"channel_id":"2","name":"new"}),
    ("archive_channel", {"channel_id":"2"}),
])
def test_channel_scope_blocks_category_mutations(plugin,action,args):
    with config(plugin,allowed_channel_ids=["2"]), patch.object(plugin,"_discord_request",return_value=channel(kind=4)) as req:
        result=call(plugin,action,**args)
        assert "error" in result
        req.assert_called_once_with("GET","/channels/2","fixture-token")


def test_guild_scope_allows_category_mutation(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request",side_effect=[channel(kind=4),channel(kind=4)]) as req:
        assert call(plugin,"update_channel",channel_id="2",name="new")["success"]
        assert [c.args[0] for c in req.call_args_list]==["GET","PATCH"]


def test_scope_rejects_cross_guild_channel_move_even_when_both_allowed(plugin):
    with config(plugin,allowed_guild_ids=["1","9"],allowed_channel_ids=["2","3"]), patch.object(plugin,"_discord_request",side_effect=[channel(),channel("3","9",4)]) as req:
        assert "error" in call(plugin,"update_channel",channel_id="2",category_id="3")
        assert [c.args[0] for c in req.call_args_list]==["GET","GET"]


def test_scope_authorizes_same_guild_category_move(plugin):
    with config(plugin,allowed_guild_ids=["1"],allowed_channel_ids=["2","3"]), patch.object(plugin,"_discord_request",side_effect=[channel(),channel("3","1",4),channel()]) as req:
        assert call(plugin,"update_channel",channel_id="2",category_id="3")["success"]
        assert [c.args[0] for c in req.call_args_list]==["GET","GET","PATCH"]


def test_scope_rejects_non_category_destination(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request",side_effect=[channel(),channel("3","1",0)]) as req:
        assert "error" in call(plugin,"archive_channel",channel_id="2",archive_category_id="3")
        assert [c.args[0] for c in req.call_args_list]==["GET","GET"]


def test_scope_disallows_mismatched_webhook_guild(plugin):
    with config(plugin,allowed_guild_ids=["1","9"]), patch.object(plugin,"_discord_request",side_effect=[{"id":"5","channel_id":"2","guild_id":"9"},channel()]) as req:
        assert "error" in call(plugin,"delete_webhook",webhook_id="5")
        assert [c.args[0] for c in req.call_args_list]==["GET","GET"]


def test_cross_tool_action_does_not_perform_scope_lookup(plugin):
    with config(plugin,allowed_guild_ids=["1"]), patch.object(plugin,"_discord_request") as req:
        assert "Unknown discord_roles_members action" in call(plugin,"send_message",roles=True,channel_id="2",content="hello")["error"]
        assert "Unknown discord_channels action" in call(plugin,"inspect_permissions",channel_id="2")["error"]
        req.assert_not_called()


def test_policy_is_rechecked_per_call(plugin):
    with patch.object(plugin,"_load_config",side_effect=[{"scope":{"allowed_actions":["list_roles"]}},{"scope":{"allowed_actions":[]}}]), patch.object(plugin,"_discord_request",return_value=[]) as req:
        assert call(plugin,"list_roles",roles=True,guild_id="1")["success"]
        assert "error" in call(plugin,"list_roles",roles=True,guild_id="1")
        req.assert_called_once()
