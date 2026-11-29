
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


def call(p, action, **kwargs):
    return json.loads(p._roles_members_handler({"action":action, **kwargs}))


def role(id, position, managed=False, permissions="0"):
    return {"id":id,"position":position,"managed":managed,"permissions":permissions,"name":"fixture"}


def server():
    return {"id":"1","owner_id":"99","roles":[role("1",0),role("20",5,True,"8"),
        role("30",5),role("10",5),role("40",2),role("50",1,True),role("60",2,False,"8")]}


def fixture_request(method,path,credential,*body,**kw):
    if method != "GET":
        return None
    if path=="/users/@me":
        return {"id":"2"}
    if path=="/guilds/1":
        return server()
    members={"2":["20"],"3":["40"],"4":["10"],"5":["60"],"99":[],"6":[]}
    if path.startswith("/guilds/1/members/"):
        id=path.split("/")[-1]
        return {"user":{"id":id},"roles":members[id]}
    raise AssertionError(path)


@pytest.mark.parametrize("role_id,expected", [("40",True),("30",True),("10",False),("20",False),("50",False),("1",False)])
def test_inspect_role(plugin,role_id,expected):
    with patch.object(plugin,"_discord_request",side_effect=fixture_request) as req:
        r=call(plugin,"inspect_hierarchy",guild_id="1",role_id=role_id)
    assert r["success"] is True
    assert r["role"]["assignable_by_hierarchy"] is expected
    assert r["bot"]["highest_role"]["id"]=="20"
    assert all(c.args[0]=="GET" for c in req.call_args_list)


@pytest.mark.parametrize("user_id,expected,timeout", [("3",True,True),("4",False,False),("5",True,False),("99",False,False),("2",False,False),("6",True,True)])
def test_inspect_member(plugin,user_id,expected,timeout):
    with patch.object(plugin,"_discord_request",side_effect=fixture_request):
        r=call(plugin,"inspect_hierarchy",guild_id="1",user_id=user_id)
    assert r["member"]["moderatable_by_hierarchy"] is expected
    assert r["member"]["timeout_eligible_by_hierarchy"] is timeout
    assert r["member"]["is_owner"] is (user_id=="99")


def test_default_inspection_requires_no_target(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture_request) as req:
        r=call(plugin,"inspect_hierarchy",guild_id="1")
    assert r["bot"]["highest_role"]["id"]=="20"
    assert r["bot"]["administrator"] is True
    assert req.call_count==3


def test_inspection_validates_response_identity(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[{"id":"2"},{"id":"9","owner_id":"99","roles":[]}]) as req:
        r=call(plugin,"inspect_hierarchy",guild_id="1")
    assert "error" in r
    assert req.call_count==2


def test_inspection_respects_scope(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["3"]}}), patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"inspect_hierarchy",guild_id="1")
        req.assert_not_called()


def test_default_mutations_do_not_add_network_calls(plugin):
    with patch.object(plugin,"_discord_request",return_value=None) as req:
        assert call(plugin,"assign_role",guild_id="1",user_id="3",role_id="40")["success"]
        req.assert_called_once_with("PUT","/guilds/1/members/3/roles/40","fixture-token")


@pytest.mark.parametrize("action,params",[
    ("assign_role",{"role_id":"10","user_id":"3"}),
    ("remove_role",{"role_id":"50","user_id":"3"}),
    ("delete_role",{"role_id":"1"}),
    ("update_role",{"role_id":"10","name":"new"}),
    ("kick_member",{"user_id":"4"}),
    ("ban_member",{"user_id":"99"}),
    ("update_member",{"user_id":"5","timeout_minutes":5}),
    ("reorder_roles",{"positions":[{"id":"40","position":6}]}),
])
def test_optional_preflight_rejects_known_blockers(plugin,action,params):
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":True,"destructive_actions":["delete_role","kick_member","ban_member"]}), patch.object(plugin,"_discord_request",side_effect=fixture_request) as req:
        r=call(plugin,action,guild_id="1",**params)
    assert "error" in r
    assert r["hierarchy_blocked"] is True
    assert all(c.args[0]=="GET" for c in req.call_args_list)


def test_optional_preflight_allows_valid_assignment(plugin):
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":True}), patch.object(plugin,"_discord_request",side_effect=fixture_request) as req:
        r=call(plugin,"assign_role",guild_id="1",user_id="4",role_id="40")
    assert r["success"]
    assert req.call_args_list[-1].args[:2]==("PUT","/guilds/1/members/4/roles/40")


def test_optional_preflight_does_not_prevent_banning_nonmember(plugin):
    def request(method,path,credential,*body,**kwargs):
        if path=="/guilds/1/members/77":
            raise plugin.DiscordAPIError(404,'{"code":10007}')
        return fixture_request(method,path,credential,*body,**kwargs)
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":True,"destructive_actions":["ban_member"]}), patch.object(plugin,"_discord_request",side_effect=request) as req:
        assert call(plugin,"ban_member",guild_id="1",user_id="77")["success"]
        assert req.call_args_list[-1].args[:2]==("PUT","/guilds/1/bans/77")


def test_optional_preflight_preserves_offline_preview(plugin):
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":True}), patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"assign_role",guild_id="1",user_id="3",role_id="40",dry_run=True)
        assert r["dry_run"] is True
        req.assert_not_called()


def test_opt_in_preflight_lookup_failure_is_not_success(plugin):
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":True}), patch.object(plugin,"_discord_request",side_effect=plugin.DiscordAPIError(403,'{"code":50013}')) as req:
        r=call(plugin,"assign_role",guild_id="1",user_id="3",role_id="40")
        assert r["http_status"]==403
        req.assert_called_once()


def test_partial_role_snapshot_is_not_a_positive_diagnosis(plugin):
    def request(method,path,credential,*body):
        if path=="/guilds/1/members/2":
            return {"user":{"id":"2"},"roles":["987"]}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"inspect_hierarchy",guild_id="1")
    assert "error" in r and "success" not in r


def test_invalid_preflight_config_denies_without_network(plugin):
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":"false"}), patch.object(plugin,"_discord_request") as req:
        assert "hierarchy_preflight" in call(plugin,"assign_role",guild_id="1",role_id="40",user_id="3")["error"]
        req.assert_not_called()


def test_self_nickname_does_not_trigger_hierarchy_block(plugin):
    with patch.object(plugin,"_load_config",return_value={"hierarchy_preflight":True}), patch.object(plugin,"_discord_request",side_effect=fixture_request) as req:
        assert call(plugin,"update_member",guild_id="1",user_id="2",nickname="new")["success"]
        assert req.call_args_list[-1].args[:2]==("PATCH","/guilds/1/members/2")
