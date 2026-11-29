"""Ensure design guidance is discoverable and examples use real tool fields."""
import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from conftest import _load_plugin_module

GUIDE = Path(__file__).resolve().parents[1] / "skills/administering-discord/references/embed-design.md"
EXAMPLES = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", GUIDE.read_text(), re.S)]


def test_design_reference_discovery():
    assert len(EXAMPLES) == 3
    assert "(references/embed-design.md)" in (GUIDE.parent.parent / "SKILL.md").read_text()
    plugin = _load_plugin_module()
    assert "embed-design" in plugin._CHANNELS_SCHEMA["description"]
    assert "embed-design" in plugin.embed_schema()["description"]

    class Context:
        def register_tool(self, **kwargs):
            pass

        def register_skill(self, name, path, description):
            self.skill = (name, path, description)

    ctx = Context()
    plugin.register(ctx)
    assert ctx.skill[0] == "administering-discord"
    assert ctx.skill[1].parent / "references/embed-design.md" == GUIDE
    assert "embeds" in ctx.skill[2] and "announcements" in ctx.skill[2]



@pytest.mark.parametrize("payload", EXAMPLES)
def test_design_examples_preserve_payload(payload):
    plugin = _load_plugin_module()
    with patch.object(plugin, "_get_bot_token", return_value="fixture-token"), \
            patch.object(plugin, "_load_config", return_value={}), \
            patch.object(plugin, "_discord_request") as request:
        for action, args in (("send_message", {}), ("edit_message", {"message_id":"3"}),
                             ("create_thread", {"type":"forum", "name":"Example"})):
            result = json.loads(plugin._channels_handler({
                "action":action, "channel_id":"2", "dry_run":True, **args, **payload
            }))
            assert result.get("dry_run") is True, result
            body = result["body"]["message"] if action == "create_thread" else result["body"]
            assert body["embeds"] == payload["embeds"]
            assert body["allowed_mentions"] == {"parse":[]}
        request.assert_not_called()


def test_design_advice_does_not_change_api_limits():
    p = _load_plugin_module()
    schema = p.embed_schema()
    assert schema["maxItems"] == 10
    assert schema["items"]["properties"]["fields"]["maxItems"] == 25
    assert schema["items"]["properties"]["description"]["maxLength"] == 4096
    with patch.object(p, "_get_bot_token", return_value="fixture-token"), \
            patch.object(p, "_load_config", return_value={}):
        result = json.loads(p._channels_handler({
            "action":"send_message","channel_id":"2","dry_run":True,
            "embeds":[{"description":"x"*4096}]
        }))
    assert result.get("dry_run") is True


def test_routine_delivery_does_not_require_browser_inspection():
    guide = GUIDE.read_text()
    skill = (GUIDE.parent.parent / "SKILL.md").read_text()
    assert "A confirmed API receipt is sufficient for routine delivery" in skill
    assert "stop after a successful API receipt" in guide
    assert "not appearance" in guide
    assert "Do not launch browsers, enumerate tabs" in guide
    assert "Never resend or edit a confirmed post" in guide
