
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


def inspect(p, **args):
    return json.loads(p._roles_members_handler({"action":"inspect_capabilities", **args}))


def fixture_request(method,path,credential,*body):
    assert method == "GET"
    if path == "/users/@me":
        return {"id":"2","bot":True}
    if path == "/applications/@me":
        return {"id":"2","flags":(1<<15)|(1<<18),"owner":{"email":"private@example.invalid"},"verify_key":"private-fixture"}
    if path == "/guilds/1":
        return {"id":"1","features":["COMMUNITY"],"owner_id":"99"}
    if path == "/channels/3":
        return {"id":"3","guild_id":"1","type":0}
    if path == "/guilds/1/permissions/member/2":
        return {"permissions":str((1<<28)|(1<<1))}
    if path == "/channels/3/permissions/member/2":
        return {"permissions":str((1<<10)|(1<<11)|(1<<16))}
    raise AssertionError(path)


def test_guild_capabilities_without_config(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture_request) as req:
        r=inspect(plugin,guild_id="1")
    assert r["success"] and r["complete"]
    assert r["scope"]=="guild"
    assert r["guild_features"]==["COMMUNITY"]
    assert r["capabilities"]["manage_roles"]["permission_status"]=="present"
    assert r["capabilities"]["ban_members"]["permission_status"]=="missing"
    assert r["application_intents"]["guild_members"]=="limited"
    assert r["application_intents"]["message_content"]=="full"
    assert r["application_intents"]["presences"]=="not_indicated"
    assert r["gateway_subscriptions"]=="unknown"
    assert all(c.args[0]=="GET" for c in req.call_args_list)
    assert "private-fixture" not in json.dumps(r)
    assert "private@example.invalid" not in json.dumps(r)


def test_channel_report_distinguishes_message_history_and_attachments(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture_request):
        r=inspect(plugin,channel_id="3")
    assert r["scope"]=="channel"
    assert r["guild_id"]=="1"
    assert r["channel_type"]==0
    assert r["capabilities"]["read_message_history"]["permission_status"]=="present"
    assert r["capabilities"]["send_messages"]["permission_status"]=="present"
    assert r["capabilities"]["attach_files"]["permission_status"]=="missing"
    assert "manage_guild" not in r["capabilities"]
    assert "guild_features" not in r


def test_thread_uses_thread_send_permission(plugin):
    def request(method,path,credential,*body):
        if path=="/channels/3":
            return {"id":"3","guild_id":"1","type":11,"thread_metadata":{"archived":True,"locked":True}}
        if path=="/channels/3/permissions/member/2":
            return {"permissions":str((1<<10)|(1<<11)|(1<<38))}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,channel_id="3")
    assert r["capabilities"]["send_messages"]["required_permissions"]==["view_channel","send_messages_in_threads"]
    assert r["thread_state"]=={"archived":True,"locked":True}
    assert r["capabilities"]["send_messages"]["permission_status"]=="present"
    assert "thread" in r["limitations"].lower()


def test_forum_parent_does_not_report_normal_message_sending(plugin):
    def request(method,path,credential,*body):
        if path=="/channels/3":
            return {"id":"3","guild_id":"1","type":15}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,channel_id="3")
    assert "send_messages" not in r["capabilities"]
    assert r["capabilities"]["create_forum_post"]["permission_status"]=="present"


def test_administrator_is_reported_as_permission_bypass_not_guarantee(plugin):
    def request(method,path,credential,*body):
        if "/permissions/" in path:
            return {"permissions":"8"}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,guild_id="1")
    assert r["administrator"] is True
    assert r["capabilities"]["ban_members"]["permission_status"]=="present"
    assert "not" in r["limitations"]


def test_missing_view_channel_masks_other_channel_permissions(plugin):
    def request(method,path,credential,*body):
        if "/permissions/" in path:
            return {"permissions":str((1<<11)|(1<<16))}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,channel_id="3")
    assert r["capabilities"]["send_messages"]["permission_status"]=="missing"
    assert r["capabilities"]["send_messages"]["missing_permissions"]==["view_channel"]


@pytest.mark.parametrize("bad",[None,{},{"flags":True},{"flags":-1},{"id":"9","flags":0}])
def test_invalid_application_metadata_is_unknown(plugin,bad):
    def request(method,path,credential,*body):
        if path=="/applications/@me":
            return bad
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,guild_id="1")
    assert r["success"] and not r["complete"]
    assert set(r["application_intents"].values())=={"unknown"}


def test_full_flags_field_is_preferred(plugin):
    def request(method,path,credential,*body):
        if path=="/applications/@me":
            return {"id":"2","flags":0,"flags_new":str((1<<18)|(1<<40))}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,guild_id="1")
    assert r["application_intents"]["message_content"]=="full"


def test_application_lookup_denied_does_not_discard_permission_report(plugin):
    def request(method,path,credential,*body):
        if path=="/applications/@me":
            raise plugin.DiscordAPIError(403,'{"message":"private-fixture"}')
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,guild_id="1")
    assert r["success"] and not r["complete"]
    assert r["application_intents"]["message_content"]=="unknown"
    assert "private-fixture" not in json.dumps(r)


def test_permission_lookup_error_is_not_missing_permission_claim(plugin):
    def request(method,path,credential,*body):
        if "/permissions/" in path:
            raise plugin.DiscordAPIError(403,'{"code":50013}')
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,channel_id="3")
    assert r["success"] and not r["complete"]
    assert r["permissions"] is None
    assert r["capabilities"]["send_messages"]["permission_status"]=="unknown"


@pytest.mark.parametrize("args",[{},{"guild_id":"1","channel_id":"3"},{"guild_id":"0"},{"channel_id":"invalid"}])
def test_invalid_scope_does_not_call_api(plugin,args):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in inspect(plugin,**args)
        req.assert_not_called()


def test_channel_scope_cannot_be_bypassed(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["3"]}}), patch.object(plugin,"_discord_request") as req:
        assert "error" in inspect(plugin,guild_id="1")
        assert "error" in inspect(plugin,channel_id="4")
        req.assert_not_called()


def test_discovery_does_not_change_tool_schema(plugin):
    before=json.dumps(plugin._ROLES_MEMBERS_SCHEMA,sort_keys=True)
    with patch.object(plugin,"_discord_request",side_effect=fixture_request):
        inspect(plugin,guild_id="1")
    assert json.dumps(plugin._ROLES_MEMBERS_SCHEMA,sort_keys=True)==before


def test_automod_and_event_permissions_are_advisory(plugin):
    def request(method,path,credential,*body):
        if "/permissions/" in path:
            return {"permissions":str((1<<5)|(1<<44))}
        return fixture_request(method,path,credential,*body)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=inspect(plugin,guild_id="1")
    assert r["capabilities"]["manage_automod"]["permission_status"]=="present"
    assert r["capabilities"]["automod_timeout"]["missing_permissions"]==["moderate_members"]
    assert r["capabilities"]["create_external_event"]["permission_status"]=="present"
    assert r["capabilities"]["manage_other_external_events"]["permission_status"]=="missing"
