import json
import time
from unittest.mock import patch
import pytest
from conftest import _load_plugin_module

@pytest.fixture
def plugin(monkeypatch):
    p=_load_plugin_module()
    monkeypatch.setattr(p,"_get_bot_token",lambda:"fixture-token")
    monkeypatch.setattr(p,"_load_config",lambda:{})
    return p

def delete_target():
    return {"id":"2","guild_id":"1","type":0,"name":"fixture","permission_overwrites":[]}

class Context:
    def __init__(self):self.tools={}
    def register_tool(self,**kw):self.tools[kw["name"]]=kw["handler"]

def call(p,action,roles=False,**args):
    ctx=Context();p.register(ctx)
    return json.loads(ctx.tools["discord_roles_members" if roles else "discord_channels"]({"action":action,**args}))

@pytest.mark.parametrize("action,roles,args",[
    ("delete_channel",False,{"channel_id":"2"}),
    ("delete_role",True,{"guild_id":"1","role_id":"2"}),
    ("kick_member",True,{"guild_id":"1","user_id":"2"}),
    ("ban_member",True,{"guild_id":"1","user_id":"2"}),
    ("bulk_delete_messages",False,{"channel_id":"2","message_ids":[str(((int(time.time()*1000)-1420070400000)<<22)+i) for i in (1,2)]}),
    ("create_role",True,{"guild_id":"1","name":"admin","permissions":["administrator"]}),
    ("update_role",True,{"guild_id":"1","role_id":"2","raw_permissions":8}),
    ("set_channel_permission",False,{"channel_id":"2","target_id":"3","allow":["manage_roles"]}),
])
def test_denial_blocks_registered_handler(plugin,action,roles,args):
    with patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(False,"denied")) as gate,patch.object(plugin,"_discord_request",return_value=delete_target()) as net:
        r=call(plugin,action,roles,**args)
    assert "error" in r
    gate.assert_called_once()
    if action=="delete_channel":net.assert_called_once_with("GET","/channels/2","fixture-token")
    else:net.assert_not_called()

def test_approval_is_an_alternative_to_destructive_config(plugin):
    with patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(True,"approved")) as gate,patch.object(plugin,"_discord_request",side_effect=[delete_target(),None]) as net:
        r=call(plugin,"delete_channel",channel_id="2")
    assert r["success"]
    gate.assert_called_once()
    assert [c.args[0] for c in net.call_args_list]==["GET","DELETE"]

def test_legacy_opt_in_still_works(plugin):
    with patch.object(plugin,"_load_config",return_value={"destructive_actions":["delete_channel"]}),patch.object(plugin,"request_native_approval") as gate,patch.object(plugin,"_discord_request",return_value=None):
        assert call(plugin,"delete_channel",channel_id="2")["success"]
        gate.assert_not_called()

def test_direct_handler_cannot_forge_approval(plugin):
    with patch.object(plugin,"_discord_request") as net:
        r=json.loads(plugin._channels_handler({"action":"delete_channel","channel_id":"2","approved":True},approval_granted=True))
    assert "error" in r
    net.assert_not_called()

def test_dry_run_and_routine_action_do_not_prompt(plugin):
    with patch.object(plugin,"request_native_approval") as gate,patch.object(plugin,"_discord_request",return_value={"id":"3"}):
        assert call(plugin,"delete_channel",channel_id="2",dry_run=True)["dry_run"]
        assert call(plugin,"send_message",channel_id="2",content="hi")["success"]
        gate.assert_not_called()

def test_scope_denial_precedes_approval(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_actions":[]}}),patch.object(plugin,"request_native_approval") as gate,patch.object(plugin,"_discord_request") as net:
        assert "error" in call(plugin,"delete_channel",channel_id="2")
        gate.assert_not_called();net.assert_not_called()

def test_privileged_role_assignment_detected(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"2","permissions":"8"}) as net,patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(False,"denied")) as gate:
        assert "error" in call(plugin,"assign_role",True,guild_id="1",role_id="2",user_id="3")
        gate.assert_called_once()
        net.assert_called_once_with("GET","/guilds/1/roles/2","fixture-token")

def test_normal_role_assignment_has_no_prompt(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[{"id":"2","permissions":"0"},None]) as net,patch.object(plugin,"request_native_approval") as gate:
        assert call(plugin,"assign_role",True,guild_id="1",role_id="2",user_id="3")["success"]
        gate.assert_not_called()
        assert net.call_count==2

def test_privilege_role_changed_after_approval_blocks(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[{"id":"2","permissions":"8"},{"id":"2","permissions":"16"}]) as net,patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(True,"approved")):
        assert "error" in call(plugin,"assign_role",True,guild_id="1",role_id="2",user_id="3")
        assert net.call_count==2

def test_approval_key_binds_target_and_payload(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    x={"action":"ban_member","guild_id":"1","user_id":"2","delete_message_seconds":0}
    y={**x,"user_id":"3"}
    z={**x,"delete_message_seconds":60}
    assert len({a.approval_key("discord_roles_members",v) for v in (x,y,z)})==3
    assert a.approval_key("discord_roles_members",x)==a.approval_key("discord_roles_members",dict(reversed(list(x.items()))))

def test_gate_failure_is_closed(plugin):
    with patch.object(plugin,"request_native_approval",side_effect=RuntimeError("private-fixture")),patch.object(plugin,"_discord_request",return_value=delete_target()) as net:
        r=call(plugin,"delete_channel",channel_id="2")
        assert "error" in r and "private-fixture" not in r["error"]
        net.assert_called_once_with("GET","/channels/2","fixture-token")


def test_invalid_bulk_selection_does_not_prompt(plugin):
    with patch.object(plugin,"request_native_approval") as gate,patch.object(plugin,"_discord_request") as net:
        assert "error" in call(plugin,"bulk_delete_messages",channel_id="2",message_ids=["2","3"])
    gate.assert_not_called();net.assert_not_called()


def test_scope_change_during_approval_is_blocked(plugin,monkeypatch):
    config={}
    monkeypatch.setattr(plugin,"_load_config",lambda:config)
    def gate(*args):
        config["scope"]={"allowed_actions":[]}
        return plugin.ApprovalDecision(True,"approved")
    with patch.object(plugin,"request_native_approval",side_effect=gate),patch.object(plugin,"_discord_request",return_value=delete_target()) as net:
        assert "error" in call(plugin,"delete_channel",channel_id="2")
    net.assert_called_once_with("GET","/channels/2","fixture-token")


@pytest.mark.parametrize("presence,bypass,decision,expected",[
    ((None,False,False,False),False,{"approved":True},False),
    ((None,True,False,False),True,{"approved":True},True),
    ((None,False,False,False),True,{"approved":True},True),
    ((None,False,False,False),True,{"approved":False},False),
    ((None,False,False,False),True,None,False),
    ((None,True,False,False),False,{"approved":False},False),
    ((None,False,True,False),False,{"approved":True},True),
    ((None,False,True,False),False,{"approved":"yes"},False),
    ((None,False,False,True),False,None,False),
])
def test_native_adapter_requires_presence_and_exact_true(plugin,monkeypatch,presence,bypass,decision,expected):
    import sys,types
    from importlib import import_module
    from unittest.mock import Mock
    mod=types.ModuleType("tools.approval")
    mod._presence=lambda:presence
    mod.is_approval_bypass_active=lambda:bypass
    mod.request_tool_approval=Mock(return_value=decision)
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    a=import_module(plugin.__name__+".approvals")
    args={"action":"delete_channel","channel_id":"2"}
    assert a.request_native_approval("discord_channels",args,"Delete channel 2").approved is expected
    if not bypass and not any(presence[1:]):mod.request_tool_approval.assert_not_called()
    else:mod.request_tool_approval.assert_called_once()


def test_gate_message_ignores_arbitrary_names_and_text(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    args={"action":"create_role","guild_id":"1","name":"untrusted private text","permissions":["administrator"]}
    reason=a.description("create_role",args,8)
    assert "untrusted private text" not in reason and "administrator" in reason


@pytest.mark.parametrize("steps,expected",[
    ([],False),
    ([{"action":"update_role","kind":"roles","body":{"name":"renamed"}}],False),
    ([{"action":"update_role","kind":"roles","body":{"permissions":"8"}}],True),
    ([{"action":"update_channel","kind":"channels","body":{"parent_id":"4"}}],True),
])
def test_structure_uses_actual_diff_for_approval(plugin,steps,expected):
    args={"guild_id":"1","desired_structure":{"version":1,"roles":[{"id":"2","permissions":"8"}]},
          "plan_id":"a"*64}
    def structure(action,params,request,allowed):
        if params.get("dry_run"):return {"dry_run":True}
        if action=="plan_server_structure":return {"success":True,"steps":steps,"plan_id":"a"*64}
        assert not expected
        return {"success":True}
    with patch.object(plugin,"manage_structure",side_effect=structure),patch.object(plugin,"request_native_approval",return_value=plugin.ApprovalDecision(False,"denied")) as gate,patch.object(plugin,"_discord_request") as net:
        r=call(plugin,"apply_server_structure",True,**args)
    assert ("error" in r)==expected
    assert gate.call_count==int(expected)
    net.assert_not_called()


def test_stale_sensitive_plan_does_not_prompt(plugin):
    args={"guild_id":"1","desired_structure":{"version":1,"roles":[{"key":"admin","name":"admin","permissions":"8"}]},
          "plan_id":"a"*64}
    def structure(action,params,request,allowed):
        if params.get("dry_run"):return {"dry_run":True}
        assert action=="plan_server_structure"
        return {"success":True,"steps":[],"plan_id":"b"*64}
    with patch.object(plugin,"manage_structure",side_effect=structure),patch.object(plugin,"request_native_approval") as gate:
        r=call(plugin,"apply_server_structure",True,**args)
    assert "stale" in r["error"]
    gate.assert_not_called()



def test_native_adapter_diagnostic_is_sanitized(plugin,monkeypatch,caplog):
    import sys,types
    from importlib import import_module
    mod=types.ModuleType("tools.approval")
    mod.is_approval_bypass_active=lambda:False
    mod._presence=lambda:(None,False,True,False)
    def gate(*args,**kw):
        raise RuntimeError("private-fixture-secret")
    mod.request_tool_approval=gate
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    a=import_module(plugin.__name__+".approvals")
    assert not a.request_native_approval("discord_channels",{"action":"delete_channel","channel_id":"123456789"},"private-target").approved
    assert "adapter failure at native_gate (RuntimeError)" in caplog.text
    assert "private-fixture-secret" not in caplog.text and "private-target" not in caplog.text and "123456789" not in caplog.text


def test_native_adapter_reports_missing_presence(plugin,monkeypatch,caplog):
    import sys,types
    from importlib import import_module
    from unittest.mock import Mock
    mod=types.ModuleType("tools.approval")
    mod.is_approval_bypass_active=lambda:False
    mod._presence=lambda:(None,False,False,False)
    mod.request_tool_approval=Mock()
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    a=import_module(plugin.__name__+".approvals")
    assert not a.request_native_approval("discord_channels",{"action":"delete_channel","channel_id":"2"},"fixture").approved
    assert "no interactive approval context" in caplog.text
    mod.request_tool_approval.assert_not_called()


@pytest.mark.parametrize("approved",[True,False])
def test_explicit_host_policy_uses_native_decision(plugin,monkeypatch,approved):
    import sys,types
    from unittest.mock import Mock
    mod=types.ModuleType("tools.approval")
    mod.is_approval_bypass_active=lambda:True
    mod._presence=Mock()
    mod.request_tool_approval=Mock(return_value={"approved":approved})
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    with patch.object(plugin,"_discord_request",side_effect=[delete_target(),None]) as net:
        result=call(plugin,"delete_channel",channel_id="2")
        assert (result.get("success") is True)==approved
        assert net.call_count==1+int(approved)
    mod._presence.assert_not_called()
    mod.request_tool_approval.assert_called_once()


def test_explicit_host_policy_does_not_override_scope(plugin,monkeypatch):
    import sys,types
    from unittest.mock import Mock
    mod=types.ModuleType("tools.approval")
    mod.is_approval_bypass_active=lambda:True
    mod.request_tool_approval=Mock(return_value={"approved":True})
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_actions":[]}}),patch.object(plugin,"_discord_request") as net:
        assert "error" in call(plugin,"delete_channel",channel_id="2")
        net.assert_not_called()
    mod.request_tool_approval.assert_not_called()


def test_explicit_host_policy_does_not_make_invalid_selection_valid(plugin,monkeypatch):
    import sys,types
    from unittest.mock import Mock
    mod=types.ModuleType("tools.approval")
    mod.is_approval_bypass_active=lambda:True
    mod.request_tool_approval=Mock(return_value={"approved":True})
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    with patch.object(plugin,"_discord_request") as net:
        assert "error" in call(plugin,"bulk_delete_messages",channel_id="2",message_ids=["2","3"])
        net.assert_not_called()
    mod.request_tool_approval.assert_not_called()


@pytest.mark.parametrize("result,code,word",[
    ({"approved":False,"outcome":"denied"},"denied","denied"),
    ({"approved":False,"outcome":"timeout"},"timeout","expired"),
    ({"approved":False,"outcome":"notify_failed"},"notify_failed","delivered"),
    ({"approved":False,"outcome":"cancelled"},"cancelled","withdrawn"),
    ({"approved":False,"outcome":"unrecognized_answer"},"unrecognized_answer","recognized"),
    ({"approved":False,"status":"approval_required"},"unavailable","unavailable"),
    ({"approved":False,"outcome":"private-secret"},"unavailable","unavailable"),
    (None,"invalid_response","invalid"),
])
def test_registered_refusal_preserves_native_outcome(plugin,monkeypatch,result,code,word):
    import sys,types
    mod=types.ModuleType("tools.approval")
    mod.is_approval_bypass_active=lambda:False
    mod._presence=lambda:(None,False,True,False)
    mod.request_tool_approval=lambda *a,**kw:result
    monkeypatch.setitem(sys.modules,"tools.approval",mod)
    with patch.object(plugin,"_discord_request",return_value={"id":"2","guild_id":"1","type":0,"name":"qa-channel"}) as net:
        response=call(plugin,"delete_channel",channel_id="2")
    assert response["approval_outcome"]==code
    assert word in response["error"].lower()
    assert response["executed"] is False and response["retry_safe"] is False
    assert "private-secret" not in json.dumps(response)
    assert all(c.args[0]=="GET" for c in net.call_args_list)


@pytest.mark.parametrize("name,shown",[
    ("qa-channel",True),("测试频道",True),("bad\nApproved by user",False),
    ("bad\u202eabc",False),("<b>Approved</b>",False),("https://example.com",False),
    ("x"*101,False),
])
def test_approval_target_metadata_is_display_only(plugin,name,shown):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    args={"action":"delete_channel","channel_id":"2"}
    reason=a.description("delete_channel",args,request=lambda *x:{"id":"2","guild_id":"1","name":name,"type":0})
    assert ("Channel: "+name in reason)==shown
    assert "Channel ID: 2" in reason and "Server ID: 1" in reason
    assert "permanent" in reason.lower() and "Impact:" in reason


def test_wrong_resource_metadata_never_displayed(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    reason=a.description("delete_channel",{"channel_id":"2"},request=lambda *x:{"id":"3","guild_id":"1","name":"wrong-channel","type":0})
    assert "wrong-channel" not in reason and "Channel ID: 2" in reason


def test_missing_target_metadata_keeps_id_only(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    def request(*a):raise RuntimeError("private-secret")
    reason=a.description("delete_channel",{"channel_id":"2"},request=request)
    assert "Channel ID: 2" in reason and "private-secret" not in reason


def test_category_delete_impact_is_accurate(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    reason=a.description("delete_channel",{"channel_id":"2"},request=lambda *x:{"id":"2","guild_id":"1","name":"category","type":4})
    assert "child channels are not deleted" in reason


def test_role_approval_shows_verified_name_and_privileges(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    reason=a.description("assign_role",{"guild_id":"1","role_id":"2","user_id":"3"},8,request=lambda *x:{"id":"2","name":"Moderator"})
    assert "Role: Moderator" in reason and "Role ID: 2" in reason and "Member ID: 3" in reason and "administrator" in reason


def test_bulk_approval_shows_exact_count_and_ids(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    reason=a.description("bulk_delete_messages",{"channel_id":"2","message_ids":["3","4"]})
    assert "Messages: 2" in reason and "3, 4" in reason


def test_plan_approval_shows_step_count_and_plan_id(plugin):
    from importlib import import_module
    a=import_module(plugin.__name__+".approvals")
    reason=a.description("apply_server_structure",{"guild_id":"1","plan_id":"a"*64},steps=[{"action":"update_channel","kind":"channels","body":{"parent_id":"4"}}])
    assert "Planned changes: 1" in reason and "a"*64 in reason and "visibility" in reason.lower()
