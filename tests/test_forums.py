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
    return json.loads(p._channels_handler({"action":action,**args}))


def tag(id="5",name="help",moderated=False):
    return {"id":id,"name":name,"moderated":moderated,"emoji_id":None,"emoji_name":None}


def forum(tags=None,**fields):
    return {"id":"2","guild_id":"1","type":15,"flags":32,
            "available_tags":[tag(),tag("6","solved",True)] if tags is None else tags,**fields}


def post(tags=None,**fields):
    return {"id":"3","guild_id":"1","parent_id":"2","type":11,
            "applied_tags":["5"] if tags is None else tags,
            "thread_metadata":{"archived":False},**fields}


def test_list_forum_tags(plugin):
    with patch.object(plugin,"_discord_request",return_value=forum()) as req:
        r=call(plugin,"list_forum_tags",channel_id="2")
    assert r["success"] and r["tags"]==forum()["available_tags"]
    req.assert_called_once_with("GET","/channels/2","fixture-token")


def test_create_preserves_all_existing_tag_ids(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[forum(),forum([tag(),tag("6","solved",True),tag("7","news")])]) as req:
        r=call(plugin,"create_forum_tag",channel_id="2",tag_name="news")
    assert r["success"] and r["tag"]["id"]=="7"
    body=req.call_args.args[3]
    assert body["available_tags"][:2]==forum()["available_tags"]
    assert body["available_tags"][2]["name"]=="news"
    assert "id" not in body["available_tags"][2]


def test_update_preserves_unrelated_tags_and_moderation(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[forum(),forum([tag("5","new"),tag("6","solved",True)])]) as req:
        r=call(plugin,"update_forum_tag",channel_id="2",tag_id="5",tag_name="new")
    assert r["success"] and r["tag"]["name"]=="new"
    assert req.call_args.args[3]["available_tags"]==[tag("5","new"),tag("6","solved",True)]


def test_remove_only_explicit_tag(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[forum(),forum([tag("6","solved",True)])]) as req:
        r=call(plugin,"delete_forum_tag",channel_id="2",tag_id="5")
    assert r["success"]
    assert req.call_args.args[3]["available_tags"]==[tag("6","solved",True)]


def test_no_accidental_delete_last_required_tag(plugin):
    current=forum([tag()]);current["flags"]=16
    with patch.object(plugin,"_discord_request",return_value=current) as req:
        assert "error" in call(plugin,"delete_forum_tag",channel_id="2",tag_id="5")
        req.assert_called_once()


@pytest.mark.parametrize("action,options",[
    ("create_forum_tag",{"tag_name":""}),("create_forum_tag",{"tag_name":"a"*21}),
    ("create_forum_tag",{"tag_name":"new","emoji_id":"5","emoji_name":"🙂"}),
    ("update_forum_tag",{"tag_id":"5"}),("delete_forum_tag",{"tag_id":"bad"}),
    ("update_forum_tag",{"tag_id":"5","moderated":"false"}),
    ("update_forum",{"default_sort_order":3}),("update_forum",{"requires_tag":"true"}),
    ("set_post_tags",{"applied_tags":["5"]*2}),("set_post_tags",{"applied_tags":["0"]}),
])
def test_invalid_forum_input_is_offline(plugin,action,options):
    with patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,action,channel_id="2",**options)
        req.assert_not_called()


@pytest.mark.parametrize("action,options",[
    ("create_forum_tag",{"tag_name":"news"}),("update_forum_tag",{"tag_id":"5","tag_name":"news"}),
    ("delete_forum_tag",{"tag_id":"5"}),("update_forum",{"requires_tag":True}),
    ("set_post_tags",{"applied_tags":["5"]})
])
def test_preview_stays_offline(plugin,action,options):
    with patch.object(plugin,"_discord_request") as req:
        r=call(plugin,action,channel_id="2",dry_run=True,**options)
        assert r["dry_run"] and r["method"]=="PATCH"
        req.assert_not_called()


def test_forum_update_preserves_other_flags(plugin):
    current=forum()
    receipt=forum();receipt["flags"]=48
    with patch.object(plugin,"_discord_request",side_effect=[current,receipt]) as req:
        r=call(plugin,"update_forum",channel_id="2",requires_tag=True)
    assert r["success"]
    assert req.call_args.args[3]=={"flags":48}


def test_update_media_layout_not_supported(plugin):
    current=forum();current["type"]=16
    with patch.object(plugin,"_discord_request",return_value=current) as req:
        assert "error" in call(plugin,"update_forum",channel_id="2",default_forum_layout=2)
        req.assert_called_once()


def test_set_post_tags_validates_parent_and_receipt(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[post(),forum(),post(["6"])]) as req:
        r=call(plugin,"set_post_tags",channel_id="3",applied_tags=["6"])
    assert r["success"] and r["applied_tags"]==["6"]
    assert req.call_args.args[3]=={"applied_tags":["6"]}


def test_reject_tag_from_other_parent(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[post(),forum()]) as req:
        assert "error" in call(plugin,"set_post_tags",channel_id="3",applied_tags=["9"])
        assert req.call_count==2


def test_ambiguous_tag_receipt_not_success(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[forum(),forum([tag()])]):
        r=call(plugin,"create_forum_tag",channel_id="2",tag_name="news")
    assert r["retry_safe"] is False and "success" not in r


def test_scope_blocks_parent_wide_forum_mutations(plugin):
    with patch.object(plugin,"_load_config",return_value={"scope":{"allowed_channel_ids":["2"]}}),patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,"create_forum_tag",channel_id="2",tag_name="news")
        req.assert_not_called()


@pytest.mark.parametrize("status",[None,502])
def test_uncertain_patch_requires_readback(plugin,status):
    failure=TimeoutError("private-fixture") if status is None else plugin.DiscordAPIError(status,"private-fixture")
    with patch.object(plugin,"_discord_request",side_effect=[forum(),failure]) as req:
        r=call(plugin,"create_forum_tag",channel_id="2",tag_name="news")
    assert r["retry_safe"] is False and "success" not in r
    assert "private-fixture" not in json.dumps(r)
    assert req.call_count==2


def test_definitive_discord_denial_keeps_status(plugin):
    with patch.object(plugin,"_discord_request",side_effect=[forum(),plugin.DiscordAPIError(403,'{"code":50013}')]):
        r=call(plugin,"update_forum",channel_id="2",requires_tag=True)
    assert r["http_status"]==403 and r["discord_code"]==50013


def test_get_channel_includes_forum_settings(plugin):
    with patch.object(plugin,"_discord_request",return_value=forum(default_sort_order=1,default_forum_layout=2)) as req:
        r=call(plugin,"get_channel",channel_id="2")
    assert r["channel"]["default_sort_order"]==1
    assert r["channel"]["default_forum_layout"]==2
    req.assert_called_once()


def test_invalid_existing_emoji_prevents_replacement(plugin):
    invalid=tag();invalid["emoji_id"]="invalid"
    with patch.object(plugin,"_discord_request",return_value=forum([invalid])) as req:
        assert "error" in call(plugin,"create_forum_tag",channel_id="2",tag_name="news")
        req.assert_called_once()


def test_concurrent_tag_creations_preserve_both_tags(plugin):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    entered=threading.Event()
    release=threading.Event()
    state=[tag()]
    def request(method,path,credential,*body):
        if method=="GET":
            if not entered.is_set():
                entered.set()
                assert release.wait(5)
            return forum([dict(t) for t in state])
        desired=body[0]["available_tags"]
        state[:]=[{**t,"id":t.get("id","7" if t["name"]=="one" else "8")} for t in desired]
        return forum([dict(t) for t in state])
    with patch.object(plugin,"_discord_request",side_effect=request), ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(call,plugin,"create_forum_tag",channel_id="2",tag_name="one")
        assert entered.wait(5)
        second=pool.submit(call,plugin,"create_forum_tag",channel_id="2",tag_name="two")
        release.set()
        assert first.result(5)["success"]
        assert second.result(5)["success"]
    assert {t["name"] for t in state}=={"help","one","two"}
