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

START="2030-01-01T12:00:00Z"
END="2030-01-01T13:00:00Z"

def event(**fields):
    return {"id":"2","guild_id":"1","name":"meeting","entity_type":3,"channel_id":None,
            "entity_metadata":{"location":"online"},"privacy_level":2,"status":1,
            "scheduled_start_time":START,"scheduled_end_time":END,**fields}

def test_external_event_create(plugin):
    with patch.object(plugin,"_discord_request",return_value=event()) as req:
        r=call(plugin,"create_scheduled_event",name="meeting",entity_type=3,location="online",scheduled_start_time=START,scheduled_end_time=END)
    assert r["success"] and r["event"]["id"]=="2"
    assert req.call_args.args[3]=={"name":"meeting","entity_type":3,"channel_id":None,"entity_metadata":{"location":"online"},"privacy_level":2,"scheduled_start_time":START,"scheduled_end_time":END}

@pytest.mark.parametrize("kind,channel_type",[(1,13),(2,2)])
def test_voice_stage_verify_channel(plugin,kind,channel_type):
    with patch.object(plugin,"_discord_request",side_effect=[{"id":"3","guild_id":"1","type":channel_type},event(entity_type=kind,channel_id="3",entity_metadata=None,scheduled_end_time=None)]) as req:
        assert call(plugin,"create_scheduled_event",name="meeting",entity_type=kind,channel_id="3",scheduled_start_time=START)["success"]
    assert [x.args[0] for x in req.call_args_list]==["GET","POST"]

@pytest.mark.parametrize("options",[
    {"scheduled_start_time":"2030-01-01"},{"scheduled_start_time":"2030-01-01T12:00:00"},
    {"scheduled_end_time":START},{"location":""},{"location":"x"*101},{"entity_type":True},
    {"channel_id":"3"},{"scheduled_end_time":None},{"status":2}
])
def test_invalid_external_create_is_offline(plugin,options):
    args={"name":"meeting","entity_type":3,"location":"online","scheduled_start_time":START,"scheduled_end_time":END,**options}
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"create_scheduled_event",**args)
        req.assert_not_called()

def test_create_preview(plugin):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"create_scheduled_event",name="meeting",entity_type=2,channel_id="3",scheduled_start_time=START,dry_run=True)
        assert r["dry_run"] and r["body"]["privacy_level"]==2
        req.assert_not_called()

def test_update_status_and_preserve_fields(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[event(),event(status=4)]) as req:
        assert call(plugin,"update_scheduled_event",event_id="2",status=4,reason="cancelled")["success"]
    assert req.call_args.args[3]=={"status":4}
    assert req.call_args.kwargs=={"reason":"cancelled"}

@pytest.mark.parametrize("old,new",[(1,3),(2,4),(3,2),(4,1)])
def test_invalid_status_transition(plugin,old,new):
    with patch.object(plugin,"_discord_request",return_value=event(status=old)) as req:
        assert "error" in call(plugin,"update_scheduled_event",event_id="2",status=new)
        req.assert_called_once()

def test_update_time_checks_existing_end(plugin):
    with patch.object(plugin,"_discord_request",return_value=event()) as req:
        assert "error" in call(plugin,"update_scheduled_event",event_id="2",scheduled_start_time="2030-01-01T14:00:00Z")
        req.assert_called_once()

def test_update_external_transition_requires_complete_data(plugin):
    with patch.object(plugin,"_discord_request",return_value=event(entity_type=2,channel_id="3",entity_metadata=None)) as req:
        assert "error" in call(plugin,"update_scheduled_event",event_id="2",entity_type=3)
        req.assert_called_once()

def test_channel_mismatch_denies_create(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"3","guild_id":"9","type":2}) as req:
        assert "error" in call(plugin,"create_scheduled_event",name="meeting",entity_type=2,channel_id="3",scheduled_start_time=START)
        req.assert_called_once()

def test_list_get_and_subscribers(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[[event()],event(),[{"guild_scheduled_event_id":"2","user":{"id":"5","username":"name","email":"private"}}]]) as req:
        assert call(plugin,"list_scheduled_events")["events"][0]["id"]=="2"
        assert call(plugin,"get_scheduled_event",event_id="2")["event"]["id"]=="2"
        r=call(plugin,"list_event_users",event_id="2",limit=1)
    assert r["users"]==[{"user_id":"5"}] and r["next_after"]=="5"
    assert "private" not in json.dumps(r)

def test_wrong_event_user_receipt(plugin):
    with patch.object(plugin,"_discord_request",return_value=[{"guild_scheduled_event_id":"9","user":{"id":"5"}}]):
        assert "error" in call(plugin,"list_event_users",event_id="2")

def test_event_delete_and_preview(plugin):
    with patch.object(plugin,"_discord_request",return_value=None) as req:
        assert call(plugin,"delete_scheduled_event",event_id="2",dry_run=True)["dry_run"]
        req.assert_not_called()
        assert call(plugin,"delete_scheduled_event",event_id="2")["success"]

def test_event_scope(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["3"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"list_scheduled_events")
        req.assert_not_called()

def test_unconfirmed_event_creation(plugin):
    with patch.object(plugin,"_discord_request",side_effect=TimeoutError("private")):
        r=call(plugin,"create_scheduled_event",name="meeting",entity_type=3,location="online",scheduled_start_time=START,scheduled_end_time=END)
    assert r["retry_safe"] is False and "private" not in json.dumps(r)
