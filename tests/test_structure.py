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

def role(id="2",name="helper",**kw):
    return {"id":id,"name":name,"permissions":"0","managed":False,"hoist":False,"mentionable":False,"position":1,**kw}

def channel(id="3",name="general",kind=0,parent=None,**kw):
    return {"id":id,"guild_id":"1","name":name,"type":kind,"parent_id":parent,"position":0,"permission_overwrites":[],"topic":"private-fixture",**kw}

class API:
    def __init__(self):
        self.roles=[role("1","@everyone"),role()]
        self.channels=[channel(),channel("4","category",4)]
        self.writes=[]
        self.failure=None
    def __call__(self,method,path,token,*body,**kw):
        if method=="GET":
            if path=="/guilds/1/roles":return self.roles
            if path=="/guilds/1/channels":return self.channels
            if path=="/users/@me":return {"id":"9","bot":True}
            if path=="/guilds/1/permissions/member/9":return {"permissions":"8"}
            if path.startswith("/channels/") and "/permissions/member/9" in path:return {"permissions":"8"}
            if path=="/guilds/1":return {"id":"1","owner_id":"99","roles":self.roles+[role("10","bot",position=10)]}
            if path=="/guilds/1/members/9":return {"user":{"id":"9"},"roles":["10"]}
            if path.startswith("/guilds/1/roles/"):return next(r for r in self.roles if r["id"]==path.split("/")[-1])
            if path.startswith("/channels/"):return next(r for r in self.channels if r["id"]==path.split("/")[-1])
            raise AssertionError(path)
        self.writes.append((method,path,body,kw))
        if self.failure and len(self.writes)==self.failure:raise TimeoutError("private-fixture")
        fields=body[0]
        if path=="/guilds/1/roles":
            row={**role("20","new"),**fields};self.roles.append(row);return row
        if path=="/guilds/1/channels":
            row={**channel(str(20+len(self.writes)),"new"),**fields};self.channels.append(row);return row
        rows=self.roles if "/roles/" in path else self.channels
        row=next(r for r in rows if r["id"]==path.split("/")[-1])
        row.update({k:v for k,v in fields.items() if k!="lock_permissions"})
        return row

def desired(**fields):
    return {"version":1,**fields}

def test_export_minimal_structure(plugin):
    with patch.object(plugin,"_discord_request",side_effect=API()) as req:
        result=call(plugin,"export_server_structure")
    assert result["success"] and len(result["snapshot"]["channels"])==2
    assert "private-fixture" not in json.dumps(result)
    assert req.call_count==2

def test_plan_only_diff_no_deletes(plugin):
    api=API()
    with patch.object(plugin,"_discord_request",side_effect=api):
        r=call(plugin,"plan_server_structure",desired_structure=desired(channels=[{"id":"3","name":"renamed"}]))
    assert r["success"] and len(r["steps"])==1 and r["steps"][0]["body"]=={"name":"renamed"}
    assert not api.writes and len(r["plan_id"])==64

def test_noop(plugin):
    with patch.object(plugin,"_discord_request",side_effect=API()):
        r=call(plugin,"plan_server_structure",desired_structure=desired(channels=[{"id":"3","name":"general"}]))
    assert r["steps"]==[]

def test_snapshot_roundtrip(plugin):
    with patch.object(plugin,"_discord_request",side_effect=API()):
        snapshot=call(plugin,"export_server_structure")["snapshot"]
        r=call(plugin,"plan_server_structure",desired_structure=snapshot)
    assert r["success"] and not r["steps"]

def test_create_category_then_channel(plugin):
    api=API()
    definition=desired(channels=[{"key":"child","name":"news","type":0,"parent_key":"cat"},{"key":"cat","name":"new-category","type":4}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=definition)
        r=call(plugin,"apply_server_structure",desired_structure=definition,plan_id=plan["plan_id"])
    assert r["success"] and r["verified"] and len(r["completed"])==2
    assert api.writes[0][2][0]["type"]==4
    assert api.writes[1][2][0]["parent_id"]==r["completed"][0]["id"]

def test_stale_plan_does_not_write(plugin):
    api=API()
    d=desired(channels=[{"id":"3","name":"renamed"}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        api.channels[0]["name"]="concurrent"
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes

def test_plan_hash_binds_desired(plugin):
    api=API()
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=desired(channels=[{"id":"3","name":"a"}]))
        r=call(plugin,"apply_server_structure",desired_structure=desired(channels=[{"id":"3","name":"b"}]),plan_id=plan["plan_id"])
    assert "error" in r and not api.writes

@pytest.mark.parametrize("d",[
    {"version":2},{"version":1,"delete":True},
    desired(channels=[{"id":"999","name":"x"}]),
    desired(channels=[{"id":"3","name":"x","type":2}]),
    desired(channels=[{"key":"x","name":"general","type":0}]),
    desired(channels=[{"key":"x","name":"new","type":0,"parent_key":"absent"}]),
    desired(channels=[{"id":"3","parent_id":"3"}]),
    desired(roles=[{"id":"1","permissions":"8"}]),
    desired(roles=[{"key":"r","name":"new","permissions":"invalid"}]),
])
def test_invalid_definition_no_writes(plugin,d):
    api=API()
    with patch.object(plugin,"_discord_request",side_effect=api):
        assert "error" in call(plugin,"plan_server_structure",desired_structure=d)
    assert not api.writes

def test_partial_failure_reports_confirmed_and_pending(plugin):
    api=API();api.failure=2
    d=desired(roles=[{"key":"new","name":"new-role"}],channels=[{"id":"3","name":"renamed"}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and r["retry_safe"] is False
    assert len(r["completed"])==1 and r["failed_step"]==1
    assert "private-fixture" not in json.dumps(r)

def test_apply_dry_run_is_offline(plugin):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"apply_server_structure",desired_structure=desired(),plan_id="a"*64,dry_run=True)
    assert r["dry_run"] and r["composite"] and r["requires_live_plan_validation"]
    assert "method" not in r and "path" not in r
    req.assert_not_called()

def test_scope_cannot_bypass_underlying_action(plugin):
    api=API();d=desired(channels=[{"id":"3","name":"renamed"}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_actions":["apply_server_structure"]}}):
            r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes

@pytest.mark.parametrize("action",["export_server_structure","plan_server_structure","apply_server_structure"])
def test_channel_scope_denies_whole_guild(plugin,action):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["3"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,action,desired_structure=desired(),plan_id="a"*64)
        req.assert_not_called()


def test_duplicate_key_between_role_and_category_denied(plugin):
    d=desired(roles=[{"key":"shared","name":"new-role"}],
              channels=[{"key":"shared","name":"new-category","type":4}])
    with patch.object(plugin,"_discord_request",side_effect=API()):
        assert "error" in call(plugin,"plan_server_structure",desired_structure=d)


def test_readonly_position_change_not_silently_ignored(plugin):
    with patch.object(plugin,"_discord_request",side_effect=API()):
        assert "error" in call(plugin,"plan_server_structure",desired_structure=desired(channels=[{"id":"3","position":3}]))


def test_move_uses_documented_modify_channel_payload(plugin):
    api=API()
    d=desired(channels=[{"id":"3","parent_id":"4"}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert r["success"] and api.writes==[("PATCH","/channels/3",({"parent_id":"4"},),{})]


def test_overwrite_change_invalidates_plan(plugin):
    api=API();d=desired(channels=[{"id":"3","name":"renamed"}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        api.channels[0]["permission_overwrites"]=[{"id":"1","type":0,"allow":"0","deny":"1024"}]
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes


def test_overwrite_change_in_write_receipt_requires_review(plugin):
    api=API();d=desired(channels=[{"id":"3","parent_id":"4"}])
    def request(method,path,token,*body,**kw):
        result=api(method,path,token,*body,**kw)
        if method=="PATCH":
            result["permission_overwrites"]=[{"id":"1","type":0,"allow":"0","deny":"1024"}]
        return result
    with patch.object(plugin,"_discord_request",side_effect=request):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert r["retry_safe"] is False and r["completed"]==[] and len(api.writes)==1


def test_manage_channels_preflight_denial_is_read_only(plugin):
    api=API();d=desired(channels=[{"id":"3","name":"renamed"}])
    def request(method,path,token,*body,**kw):
        if "/permissions/member/" in path:return {"permissions":"0"}
        return api(method,path,token,*body,**kw)
    with patch.object(plugin,"_discord_request",side_effect=request):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes


def test_role_update_uses_hierarchy_preflight(plugin):
    api=API();d=desired(roles=[{"id":"2","name":"new-name","permissions":"1024"}])
    with patch.object(plugin,"_discord_request",side_effect=api):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert r["success"] and api.writes[0][1]=="/guilds/1/roles/2"


def test_explicit_role_permission_grant_requires_bot_permission(plugin):
    api=API();d=desired(roles=[{"key":"new","name":"new-role","permissions":"8"}])
    def request(method,path,token,*body,**kw):
        if path=="/guilds/1/permissions/member/9":return {"permissions":str(1<<28)}
        return api(method,path,token,*body,**kw)
    with patch.object(plugin,"_discord_request",side_effect=request):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes


def test_final_readback_failure_reports_receipts(plugin):
    api=API();d=desired(channels=[{"id":"3","name":"renamed"}])
    def request(method,path,token,*body,**kw):
        if method=="GET" and path=="/guilds/1/channels" and api.writes:
            raise TimeoutError("private-fixture")
        return api(method,path,token,*body,**kw)
    with patch.object(plugin,"_discord_request",side_effect=request):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert r["retry_safe"] is False and len(r["completed"])==1
    assert "private-fixture" not in json.dumps(r)


def test_unsupported_channel_type_can_roundtrip_but_not_mutate(plugin):
    api=API();api.channels.append(channel("5","other",14))
    with patch.object(plugin,"_discord_request",side_effect=api):
        snapshot=call(plugin,"export_server_structure")["snapshot"]
        assert call(plugin,"plan_server_structure",desired_structure=snapshot)["steps"]==[]
        assert "error" in call(plugin,"plan_server_structure",desired_structure=desired(channels=[{"id":"5","name":"new"}]))


def test_target_change_between_preflight_and_write_stops_plan(plugin):
    api=API();d=desired(channels=[{"id":"3","name":"renamed"}])
    def request(method,path,token,*body,**kw):
        if method=="GET" and path=="/channels/3":
            api.channels[0]["name"]="changed-after-preflight"
        return api(method,path,token,*body,**kw)
    with patch.object(plugin,"_discord_request",side_effect=request):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes and r["completed"]==[]


def test_guild_permission_metadata_malformed_is_not_success(plugin):
    api=API();d=desired(channels=[{"id":"3","name":"renamed"}])
    def request(method,path,token,*body,**kw):
        if path=="/guilds/1/permissions/member/9":return []
        return api(method,path,token,*body,**kw)
    with patch.object(plugin,"_discord_request",side_effect=request):
        plan=call(plugin,"plan_server_structure",desired_structure=d)
        r=call(plugin,"apply_server_structure",desired_structure=d,plan_id=plan["plan_id"])
    assert "error" in r and not api.writes
