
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
    return json.loads(p._roles_members_handler({"action":"inspect_permissions", **args}))


@pytest.mark.parametrize("args,path,subject,scope",[
    ({"guild_id":"1","user_id":"2"}, "/guilds/1/permissions/member/2", "member", "guild"),
    ({"guild_id":"1","role_id":"3"}, "/guilds/1/permissions/role/3", "role", "guild"),
    ({"channel_id":"4","user_id":"2"}, "/channels/4/permissions/member/2", "member", "channel"),
    ({"channel_id":"4","role_id":"3","implicit":False}, "/channels/4/permissions/role/3?implicit=false", "role", "channel"),
])
def test_native_permission_endpoints(plugin,args,path,subject,scope):
    bits=(1<<10)|(1<<11)|(1<<52)|(1<<63)
    with patch.object(plugin,"_discord_request",return_value={"permissions":str(bits)}) as req:
        result=inspect(plugin,**args)
        req.assert_called_once_with("GET",path,"fixture-token")
    assert result["success"] is True
    assert result["subject_type"]==subject
    assert result["scope"]==scope
    assert result["permissions"]==str(bits)
    assert result["permission_names"]==["view_channel","send_messages","bypass_slowmode"]
    assert result["unknown_permission_bits"]==str(1<<63)
    assert result["source"]=="discord_api"


def test_default_subject_is_current_bot(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[{"id":"2"},{"permissions":"1024"}]) as req:
        result=inspect(plugin,guild_id="1")
    assert result["subject_id"]=="2"
    assert result["subject_type"]=="member"
    assert result["current_bot"] is True
    assert [c.args[1] for c in req.call_args_list]==["/users/@me","/guilds/1/permissions/member/2"]


@pytest.mark.parametrize("args",[
    {}, {"guild_id":"1","channel_id":"2"}, {"guild_id":"1","role_id":"2","user_id":"3"},
    {"guild_id":"1","implicit":False}, {"channel_id":"1","implicit":"false"},
    {"channel_id":"1","user_id":"1/2"}, {"guild_id":"1","role_id":None},
])
def test_invalid_scope_or_subject_is_rejected_without_network(plugin,args):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in inspect(plugin,**args)
        req.assert_not_called()


@pytest.mark.parametrize("response",[None,{},{"permissions":None},{"permissions":1},{"permissions":"-1"},{"permissions":"abc"},{"permissions":"9"*129}])
def test_invalid_permission_response_is_not_reported_as_success(plugin,response):
    with patch.object(plugin,"_discord_request",return_value=response):
        result=inspect(plugin,guild_id="1",user_id="2")
    assert "error" in result
    assert "success" not in result


def test_invalid_bot_identity_stops_lookup(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"invalid"}) as req:
        assert "error" in inspect(plugin,channel_id="1")
        req.assert_called_once_with("GET","/users/@me","fixture-token")


def test_native_error_remains_an_error(plugin):
    with patch.object(plugin,"_discord_request",side_effect=plugin.DiscordAPIError(403,'{"code":50013}')):
        result=inspect(plugin,channel_id="1",role_id="2")
    assert result["http_status"]==403
    assert result["discord_code"]==50013


def test_all_documented_named_flags(plugin):
    flags={"priority_speaker":8,"stream":9,"send_tts_messages":12,"view_guild_insights":19,
           "use_vad":25,"use_embedded_activities":39,"view_creator_monetization_analytics":41,
           "use_soundboard":42,"use_external_sounds":45,"set_voice_channel_status":48,
           "use_external_apps":50}
    assert all(plugin.PERMISSION_BITS[name]==1<<bit for name,bit in flags.items())
