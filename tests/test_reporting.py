import json
from datetime import datetime, timezone, timedelta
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

def role(id,bits,**kw):
    return {"id":id,"name":"fixture","permissions":str(bits),"managed":False,**kw}

def channel(id,kind=0,**kw):
    return {"id":id,"guild_id":"1","type":kind,"name":"fixture","permission_overwrites":[],"parent_id":None,**kw}

def overwrite(id="1",allow=0,deny=0,kind=0):
    return {"id":id,"type":kind,"allow":str(allow),"deny":str(deny)}

def snowflake(days):
    return str((int((datetime.now(timezone.utc)-timedelta(days=days)).timestamp()*1000)-1420070400000)<<22)

def fixture(method,path,token,*body):
    assert method=="GET" and not body
    if path=="/guilds/1?with_counts=true":
        return {"id":"1","roles":[role("1",1024),role("2",8),role("3",1<<28)],
                "approximate_member_count":20,"approximate_presence_count":5,
                "verification_level":0,"mfa_level":0,"explicit_content_filter":0}
    if path=="/guilds/1/channels":
        return [channel("4",4,permission_overwrites=[overwrite(deny=1024)]),
                channel("5",parent_id="4",last_message_id=snowflake(60)),
                channel("6",last_message_id=snowflake(1)),
                channel("7",15,last_message_id=None),
                channel("8",2)]
    if path=="/guilds/1/webhooks":
        return [{"id":"9","guild_id":"1","channel_id":"5","type":1,"token":"fixture-secret","url":"https://example.invalid/private"}]
    if path=="/guilds/1/roles/member-counts":
        return {"2":2,"3":7}
    raise AssertionError(path)

def test_audit_detects_privilege_and_visibility_risks(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture) as req:
        r=call(plugin,"audit_server_security")
    assert r["success"] and r["complete"]
    assert req.call_count==3 and all(x.args[0]=="GET" for x in req.call_args_list)
    codes={f["code"] for f in r["findings"]}
    assert {"privileged_role","category_visibility_mismatch","incoming_webhook","verification_disabled","moderator_mfa_disabled"}<=codes
    assert "fixture-secret" not in json.dumps(r) and "example.invalid" not in json.dumps(r)
    assert r["coverage"]["channels"]=="bot_visible_only"

def test_expected_private_channels_are_explicit(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture):
        r=call(plugin,"audit_server_security",private_channel_ids=["6","88"])
    assert any(f["code"]=="expected_private_visible" and f["resource_id"]=="6" for f in r["findings"])
    assert r["unverified_private_channel_ids"]==["88"] and not r["complete"]

def test_admin_everyone_bypasses_denied_overwrite(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("with_counts=true"):v["roles"][0]["permissions"]="8"
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security",private_channel_ids=["4"])
    assert any(f["code"]=="expected_private_visible" and f["resource_id"]=="4" for f in r["findings"])
    assert any(f["code"]=="everyone_privileged" for f in r["findings"])

def test_denied_webhook_lookup_is_unknown(plugin):
    def request(m,p,t,*b):
        if p.endswith("/webhooks"):raise plugin.DiscordAPIError(403,"fixture-secret")
        return fixture(m,p,t,*b)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security")
    assert r["success"] and not r["complete"]
    assert r["coverage"]["webhooks"]=="unavailable" and r["webhook_count"] is None
    assert "fixture-secret" not in json.dumps(r)

def test_audit_does_not_assume_missing_overwrites_are_public(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):v[1].pop("permission_overwrites")
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security",private_channel_ids=["5"])
    assert not r["complete"]
    assert r["unverified_private_channel_ids"]==["5"]
    assert not any(f["code"]=="expected_private_visible" for f in r["findings"])

def test_channel_overwrite_grant_is_detected(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):v[2]["permission_overwrites"]=[overwrite(allow=1<<29)]
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security")
    assert any(f["code"]=="everyone_channel_privileged" and f["resource_id"]=="6" for f in r["findings"])

def test_analytics_uses_aggregate_native_endpoint(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture) as req:
        r=call(plugin,"analyze_server",inactive_days=30)
    assert r["success"] and r["complete"] and req.call_count==3
    assert r["approximate_members"]==20 and r["approximate_online"]==5
    assert r["channel_counts"]["0"]==2
    assert r["activity_counts"]=={"recent":1,"older":1,"no_last_id":1,"unknown":0}
    assert {x["role_id"]:x["member_count"] for x in r["role_distribution"]}=={"2":2,"3":7}
    assert all("/members" not in x.args[1] and "/messages" not in x.args[1] for x in req.call_args_list)
    assert r["activity_basis"]=="last_message_or_post_id"

def test_analytics_unknown_not_zero(plugin):
    def request(m,p,t,*b):
        if p.endswith("/member-counts"):raise plugin.DiscordAPIError(403,"private")
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):v[1].pop("last_message_id")
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"analyze_server")
    assert r["success"] and not r["complete"]
    assert r["role_distribution"] is None and r["activity_counts"]["unknown"]==1

def test_analytics_missing_role_counts_not_assumed_zero(plugin):
    def request(m,p,t,*b):
        return {"2":2} if p.endswith("/member-counts") else fixture(m,p,t,*b)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"analyze_server")
    assert not r["complete"]
    assert next(x for x in r["role_distribution"] if x["role_id"]=="3")["member_count"] is None

@pytest.mark.parametrize("action",["audit_server_security","analyze_server"])
@pytest.mark.parametrize("scope",[{"allowed_guild_ids":["9"]},{"allowed_channel_ids":["5"]},{"allowed_actions":[]}])
def test_scope_denies_entire_report(plugin,action,scope):
    with patch.object(plugin,"_load_config",return_value={"scope":scope}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,action)
        req.assert_not_called()

@pytest.mark.parametrize("action,params",[
    ("audit_server_security",{"private_channel_ids":["bad"]}),
    ("audit_server_security",{"report_limit":0}),
    ("analyze_server",{"inactive_days":True}),
    ("analyze_server",{"inactive_days":366}),
    ("analyze_server",{"report_limit":201}),
])
def test_invalid_input_is_offline(plugin,action,params):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,action,**params)
        req.assert_not_called()

def test_wrong_guild_channel_is_rejected(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):v[0]["guild_id"]="9"
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"analyze_server")
    assert "error" in r

def test_findings_and_activity_output_are_bounded(plugin):
    with patch.object(plugin,"_discord_request",side_effect=fixture):
        a=call(plugin,"audit_server_security",report_limit=1)
        b=call(plugin,"analyze_server",report_limit=1)
    assert len(a["findings"])==1 and a["findings_truncated"]
    assert len(b["channels"])==1 and b["channels_truncated"]
    assert len(b["role_distribution"])==1 and b["roles_truncated"]
    assert sum(a["finding_counts"].values())>1

def test_rate_limit_does_not_become_unknown_success(plugin):
    def request(m,p,t,*b):
        if p.endswith("/webhooks"):raise plugin.DiscordAPIError(429,"",retry_after=60)
        return fixture(m,p,t,*b)
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security")
    assert r["http_status"]==429 and "success" not in r


def test_voice_and_stage_are_not_inactivity_candidates(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):
            v.append(channel("10",13,last_message_id=snowflake(90)))
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"analyze_server")
    assert r["channel_counts"]["2"]==1 and r["channel_counts"]["13"]==1
    assert not any(row["type"] in (2,13) for row in r["channels"])


def test_future_or_invalid_last_id_is_unknown(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):
            v[1]["last_message_id"]=snowflake(-1)
            v[2]["last_message_id"]="invalid"
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"analyze_server")
    assert r["activity_counts"]["unknown"]==2 and not r["complete"]


def test_explicit_default_role_denial_does_not_flag_public_exposure(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):
            v[1]["permission_overwrites"]=[overwrite(deny=1024),overwrite("2",allow=1024)]
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security",private_channel_ids=["5"])
    assert not any(f["code"]=="expected_private_visible" for f in r["findings"])


def test_malformed_role_count_cannot_produce_distribution(plugin):
    def request(m,p,t,*b):
        return {"2":True} if p.endswith("/member-counts") else fixture(m,p,t,*b)
    with patch.object(plugin,"_discord_request",side_effect=request):
        assert "error" in call(plugin,"analyze_server")


def test_reports_dont_return_names_or_message_content(plugin):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):
            v[1].update(name="private-fixture",topic="private-fixture",content="private-fixture")
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        for action in ("audit_server_security","analyze_server"):
            assert "private-fixture" not in json.dumps(call(plugin,action))


@pytest.mark.parametrize("bad",[
    [{"id":"2","type":0,"allow":"invalid","deny":"0"}],
    [overwrite("2"),overwrite("2")],
    [overwrite("2",allow=1024,deny=1024)],
])
def test_inconsistent_overwrites_are_unknown(plugin,bad):
    def request(m,p,t,*b):
        v=fixture(m,p,t,*b)
        if p.endswith("/channels"):v[1]["permission_overwrites"]=bad
        return v
    with patch.object(plugin,"_discord_request",side_effect=request):
        r=call(plugin,"audit_server_security",private_channel_ids=["5"])
    assert not r["complete"] and r["unverified_private_channel_ids"]==["5"]
    assert not any(f["code"]=="expected_private_visible" for f in r["findings"])
