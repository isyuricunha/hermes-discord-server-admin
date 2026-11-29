import json
from unittest.mock import patch

import pytest
from conftest import _load_plugin_module


@pytest.fixture
def plugin(monkeypatch):
    p = _load_plugin_module()
    monkeypatch.setattr(p,"_get_bot_token",lambda:"fixture-token")
    monkeypatch.setattr(p,"_load_config",lambda:{})
    return p


def call(p,action,**args):
    return json.loads(p._channels_handler({"action":action,**args}))


def thread(id="3", parent="2", guild="1", kind=11, archived=False):
    return {"id":id,"parent_id":parent,"guild_id":guild,"type":kind,
            "name":"fixture","thread_metadata":{"archived":archived,"locked":False,
                "archive_timestamp":"2026-01-01T00:00:00+00:00","auto_archive_duration":1440},
            "rate_limit_per_user":0,"applied_tags":["8"]}


def test_active_threads(plugin):
    with patch.object(plugin,"_discord_request",return_value={"threads":[thread()],"members":[]}) as req:
        r=call(plugin,"list_active_threads",guild_id="1")
    assert r["success"] and r["threads"][0]["id"]=="3"
    assert r["threads"][0]["archived"] is False
    req.assert_called_once_with("GET","/guilds/1/threads/active","fixture-token")


@pytest.mark.parametrize("mode,suffix,params,kind",[
    ("public","threads/archived/public",{"archive_before":"2026-01-02T00:00:00Z"},11),
    ("private","threads/archived/private",{"archive_before":"2026-01-02T00:00:00Z"},12),
    ("joined_private","users/@me/threads/archived/private",{"before":"99"},12),
])
def test_archived_threads(plugin,mode,suffix,params,kind):
    with patch.object(plugin,"_discord_request",side_effect=[
        {"id":"2","guild_id":"1","type":0},
        {"threads":[thread(kind=kind,archived=True)],"members":[],"has_more":True}
    ]) as req:
        r=call(plugin,"list_archived_threads",channel_id="2",archive_mode=mode,limit=10,**params)
    assert r["success"] and r["has_more"]
    assert r["next_before"]==("3" if mode=="joined_private" else "2026-01-01T00:00:00+00:00")
    from urllib.parse import urlsplit,parse_qs
    parsed=urlsplit(req.call_args.args[1])
    assert parsed.path=="/channels/2/"+suffix
    assert parse_qs(parsed.query)=={"limit":["10"],"before":[next(iter(params.values()))]}


@pytest.mark.parametrize("params",[
    {"archive_mode":"invalid"},{"archive_mode":"public","before":"99"},
    {"archive_mode":"joined_private","archive_before":"2026-01-01T00:00:00Z"},
    {"archive_before":"2026-01-01"},{"archive_before":"bad"},{"archive_before":"2026-01-01T00:00:00"},
])
def test_archive_cursor_validation(plugin,params):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"list_archived_threads",channel_id="2",**params)
        req.assert_not_called()


@pytest.mark.parametrize("bad",[{"threads":[thread(guild="9")]},{"threads":[thread(kind=0)]},{"threads":None}])
def test_active_rejects_invalid_receipts(plugin,bad):
    with patch.object(plugin,"_discord_request",return_value=bad):
        assert "error" in call(plugin,"list_active_threads",guild_id="1")


def test_archive_rejects_unrelated_parent(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[{"id":"2","guild_id":"1","type":0},{"threads":[thread(parent="9",archived=True)],"has_more":False}]):
        assert "error" in call(plugin,"list_archived_threads",channel_id="2")


def test_update_thread_offline(plugin):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,"update_thread",channel_id="3",name="new",archived=False,locked=True,
               slowmode_seconds=10,auto_archive_duration=60,dry_run=True)
        assert r["body"]=={"name":"new","archived":False,"locked":True,"rate_limit_per_user":10,"auto_archive_duration":60}
        assert r["method"]=="PATCH"
        req.assert_not_called()


@pytest.mark.parametrize("params",[{},{"archived":"false"},{"locked":None},{"invitable":1},{"slowmode_seconds":21601}])
def test_update_invalid_input(plugin,params):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"update_thread",channel_id="3",**params)
        req.assert_not_called()


def test_update_thread_verifies_target_and_receipt(plugin):
    result=thread();result["name"]="new"
    with patch.object(plugin,"_discord_request",side_effect=[thread(),result]) as req:
        r=call(plugin,"update_thread",channel_id="3",name="new")
    assert r["success"] and r["thread"]["name"]=="new"
    assert req.call_args.args[:3]==("PATCH","/channels/3","fixture-token")


def test_update_thread_cannot_modify_normal_channel(plugin):
    with patch.object(plugin,"_discord_request",return_value={"id":"3","guild_id":"1","type":0}) as req:
        assert "error" in call(plugin,"update_thread",channel_id="3",name="new")
        req.assert_called_once()


def test_update_thread_rejects_invitable_public(plugin):
    with patch.object(plugin,"_discord_request",return_value=thread()) as req:
        assert "error" in call(plugin,"update_thread",channel_id="3",invitable=True)
        req.assert_called_once()


def test_unconfirmed_update_is_not_success(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[thread(),thread(id="9")]):
        r=call(plugin,"update_thread",channel_id="3",name="new")
    assert "error" in r and r["retry_safe"] is False


def test_thread_members_paginated_minimal_output(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[thread(),[{"id":"3","user_id":"4","join_timestamp":"date","member":{"private":"not returned"}}]]) as req:
        r=call(plugin,"list_thread_members",channel_id="3",limit=1,after="2")
    assert r["members"]==[{"user_id":"4","join_timestamp":"date"}]
    assert r["next_after"]=="4"
    assert "private" not in json.dumps(r)
    assert req.call_args.args[1]=="/channels/3/thread-members?with_member=true&limit=1&after=2"


@pytest.mark.parametrize("action,method,user_id",[("join_thread","PUT",None),("leave_thread","DELETE",None),("add_thread_member","PUT","4"),("remove_thread_member","DELETE","4")])
@pytest.mark.parametrize("dry",[True,False])
def test_membership_operations(plugin,action,method,user_id,dry):
    args={"channel_id":"3","dry_run":dry}
    if user_id:args["user_id"]=user_id
    with patch.object(plugin,"_discord_request",side_effect=[thread(),None]) as req:
        r=call(plugin,action,**args)
    path="/channels/3/thread-members/"+(user_id or "@me")
    if dry:
        assert r["dry_run"] and r["path"]==path and r["method"]==method
        req.assert_not_called()
    else:
        assert r["success"]
        assert req.call_args.args[:3]==(method,path,"fixture-token")


def test_membership_rejects_archived_thread(plugin):
    with patch.object(plugin,"_discord_request",return_value=thread(archived=True)) as req:
        assert "error" in call(plugin,"join_thread",channel_id="3")
        req.assert_called_once()


@pytest.mark.parametrize("action,params",[("list_active_threads",{"guild_id":"1"}),("list_archived_threads",{"channel_id":"2"}),("join_thread",{"channel_id":"4"})])
def test_channel_scope_blocks_wider_listings(plugin,action,params):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["2","3"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,action,**params)
        req.assert_not_called()


def test_get_channel_returns_thread_state_without_another_request(plugin):
    with patch.object(plugin,"_discord_request",return_value=thread(archived=True)) as req:
        r=call(plugin,"get_channel",channel_id="3")
    assert r["channel"]["thread_metadata"]["archived"] is True
    assert r["channel"]["applied_tags"]==["8"]
    req.assert_called_once_with("GET","/channels/3","fixture-token")


def test_archived_thread_update_does_not_implicitly_reopen(plugin):
    with patch.object(plugin,"_discord_request",return_value=thread(archived=True)) as req:
        r=call(plugin,"update_thread",channel_id="3",name="new")
    assert "error" in r
    req.assert_called_once_with("GET","/channels/3","fixture-token")


def test_empty_archive_page_with_more_is_not_false_complete(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[
        {"id":"2","guild_id":"1","type":0},{"threads":[],"has_more":True}
    ]):
        r=call(plugin,"list_archived_threads",channel_id="2")
    assert "error" in r
