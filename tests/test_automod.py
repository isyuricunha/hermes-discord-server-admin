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
    return json.loads(p._roles_members_handler({"action":action,"guild_id":"1",**args}))

def rule(**fields):
    return {"id":"2","guild_id":"1","name":"filter","event_type":1,"trigger_type":1,
            "trigger_metadata":{"keyword_filter":["spam"]},"actions":[{"type":1}],
            "enabled":False,"exempt_roles":[],"exempt_channels":[],**fields}

def test_list_and_get(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[[rule()],rule()]) as req:
        assert call(plugin,"list_automod_rules")["rules"]==[rule()]
        assert call(plugin,"get_automod_rule",rule_id="2")["rule"]==rule()
    assert [c.args[1] for c in req.call_args_list]==["/guilds/1/auto-moderation/rules","/guilds/1/auto-moderation/rules/2"]

def test_create_defaults_disabled(plugin):
    with patch.object(plugin,"_discord_request",return_value=rule()) as req:
        r=call(plugin,"create_automod_rule",name="filter",trigger_type=1,
               trigger_metadata={"keyword_filter":["spam"]},automod_actions=[{"type":1}],reason="setup")
    assert r["success"]
    assert req.call_args.args[3]["enabled"] is False
    assert req.call_args.kwargs=={"reason":"setup"}

@pytest.mark.parametrize("kind,metadata,actions",[
    (1,{"regex_patterns":["spam.*"]},[{"type":3,"metadata":{"duration_seconds":60}}]),
    (3,{},[{"type":1}]),
    (4,{"presets":[1,3]},[{"type":1}]),
    (5,{"mention_total_limit":10,"mention_raid_protection_enabled":True},[{"type":2,"metadata":{"channel_id":"9"}}]),
    (6,{"keyword_filter":["spam"]},[{"type":4}]),
])
def test_trigger_types_preview(plugin,kind,metadata,actions):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"create_automod_rule",name="filter",trigger_type=kind,
               trigger_metadata=metadata,automod_actions=actions,dry_run=True)
    assert r["dry_run"] and r["body"]["event_type"]==(2 if kind==6 else 1)
    req.assert_not_called()

@pytest.mark.parametrize("fields",[
    {"trigger_type":2},{"trigger_type":True},{"trigger_metadata":{"mention_total_limit":2}},
    {"trigger_metadata":{"keyword_filter":["x"*61]}},{"trigger_metadata":{"regex_patterns":["x"]*11}},
    {"automod_actions":[]},{"automod_actions":[{"type":2,"metadata":{"channel_id":"bad"}}]},
    {"automod_actions":[{"type":3,"metadata":{"duration_seconds":2419201}}]},
    {"automod_actions":[{"type":1,"metadata":{"custom_message":"x"*151}}]},
    {"exempt_roles":["2"]*2},{"enabled":"true"},{"event_type":2},
])
def test_invalid_create_is_offline(plugin,fields):
    args={"name":"filter","trigger_type":1,"trigger_metadata":{"keyword_filter":["spam"]},
          "automod_actions":[{"type":1}],**fields}
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"create_automod_rule",**args)
        req.assert_not_called()

def test_update_reads_immutable_trigger_and_preserves_omitted_fields(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[rule(),rule(enabled=True)]) as req:
        assert call(plugin,"update_automod_rule",rule_id="2",enabled=True)["success"]
    assert req.call_args.args[3]=={"enabled":True}

def test_update_preview_marks_context_required(plugin):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"update_automod_rule",rule_id="2",enabled=False,dry_run=True)
    assert r["dry_run"] and r["requires_current_rule"]
    req.assert_not_called()

def test_update_rejects_trigger_change(plugin):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"update_automod_rule",rule_id="2",trigger_type=3,enabled=True)
        req.assert_not_called()

def test_wrong_guild_receipt(plugin):
    with patch.object(plugin,"_discord_request",return_value=rule(guild_id="9")):
        r=call(plugin,"create_automod_rule",name="filter",trigger_type=1,
               trigger_metadata={"keyword_filter":["spam"]},automod_actions=[{"type":1}])
    assert r["retry_safe"] is False

def test_delete_rule(plugin):
    with patch.object(plugin,"_discord_request",return_value=None) as req:
        assert call(plugin,"delete_automod_rule",rule_id="2")["success"]
    req.assert_called_once_with("DELETE","/guilds/1/auto-moderation/rules/2","fixture-token")

def test_scope_channel_policy_denies_automod(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["2"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"list_automod_rules")
        req.assert_not_called()


@pytest.mark.parametrize("field,value",[
    ("trigger_metadata",{"keyword_filter":["other"]}),
    ("actions",[{"type":2,"metadata":{"channel_id":"9"}}]),
    ("exempt_roles",["9"]),
])
def test_rule_receipt_confirms_explicit_nested_fields(plugin,field,value):
    with patch.object(plugin,"_discord_request",return_value=rule(**{field:value})):
        r=call(plugin,"create_automod_rule",name="filter",trigger_type=1,
               trigger_metadata={"keyword_filter":["spam"]},automod_actions=[{"type":1}],
               exempt_roles=[])
    assert r["retry_safe"] is False and "success" not in r


def test_rule_receipt_accepts_discord_default_metadata(plugin):
    response=rule(actions=[{"type":1,"metadata":{"custom_message":None}}],
                  trigger_metadata={"keyword_filter":["spam"],"regex_patterns":[]})
    with patch.object(plugin,"_discord_request",return_value=response):
        assert call(plugin,"create_automod_rule",name="filter",trigger_type=1,
                    trigger_metadata={"keyword_filter":["spam"]},automod_actions=[{"type":1}])["success"]


def test_automod_uncertain_patch_preserves_retry_guidance(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[rule(),plugin.DiscordAPIError(502,"private")]):
        r=call(plugin,"update_automod_rule",rule_id="2",enabled=True)
    assert r["retry_safe"] is False and r["http_status"]==502
    assert "private" not in json.dumps(r)
