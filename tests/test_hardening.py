import io
import json
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from conftest import _load_plugin_module

@pytest.fixture
def plugin(monkeypatch):
    p = _load_plugin_module()
    monkeypatch.setattr(p, "_get_bot_token", lambda: "fixture-token")
    monkeypatch.setattr(p, "_load_config", lambda: {})
    return p

def call(p, action, roles=False, **args):
    handler = p._roles_members_handler if roles else p._channels_handler
    return json.loads(handler({"action": action, **args}))



@pytest.mark.parametrize("action,roles,field", [
    ("list_channels",False,"guild_id"), ("delete_message",False,"channel_id"),
    ("delete_message",False,"message_id"), ("delete_webhook",False,"webhook_id"),
    ("remove_channel_permission",False,"target_id"), ("member_info",True,"user_id"),
    ("assign_role",True,"role_id"), ("revoke_invite",True,"invite_code"),
    ("send_message",False,"reply_to_message_id"), ("update_channel",False,"category_id"),
])
def test_round_01_invalid_ids(plugin, action, roles, field):
    args = dict(guild_id="1", channel_id="2", message_id="3", webhook_id="4",
                target_id="5", user_id="6", role_id="7", invite_code="abc", content="hello")
    args[field] = "../messages?limit=100"
    with patch.object(plugin, "_discord_request") as request:
        result = call(plugin, action, roles=roles, **args)
        assert field in result["error"]
        request.assert_not_called()




@pytest.mark.parametrize("roles,action,options", [
    (False,"create_channel",{"guild_id":"1","name":"general"}),
    (True,"create_role",{"guild_id":"1","name":"helper"}),
])
@pytest.mark.parametrize("bad", ["false",0,1,None,[],{}])
def test_round_02_strict_dry_run(plugin, roles, action, options, bad):
    with patch.object(plugin, "_discord_request") as request:
        assert "dry_run" in call(plugin,action,roles=roles,dry_run=bad,**options)["error"]
        request.assert_not_called()




def test_round_03_archive_preview_is_offline(plugin):
    with patch.object(plugin, "_discord_request") as request:
        result = call(plugin,"archive_channel",channel_id="1",archive_category_id="2",dry_run=True)
        assert result["dry_run"] is True
        assert result["requires_current_name"] is True
        assert result["name_prefix"] == "archive-"
        assert result["body"] == {"parent_id":"2"}
        request.assert_not_called()

