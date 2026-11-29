import re
from pathlib import Path
from unittest.mock import MagicMock

from conftest import _load_plugin_module


def test_registers_bundled_skill():
    plugin = _load_plugin_module()
    ctx = MagicMock()
    plugin.register(ctx)
    ctx.register_skill.assert_called_once()
    name, path, description = ctx.register_skill.call_args.args
    assert name == "administering-discord"
    assert Path(path) == Path(plugin.__file__).parent / "skills" / name / "SKILL.md"
    assert path.is_file()
    assert description and "Discord" in description
    assert ctx.register_tool.call_count == 2


def test_skill_uses_current_tool_contracts():
    plugin = _load_plugin_module()
    skill = Path(plugin.__file__).parent / "skills/administering-discord/SKILL.md"
    text = skill.read_text()
    assert text.startswith("---\nname: administering-discord\ndescription: ")
    assert len(text.splitlines()) < 100
    schemas = (plugin._CHANNELS_SCHEMA, plugin._ROLES_MEMBERS_SCHEMA)
    actions = {action for schema in schemas
               for action in schema["parameters"]["properties"]["action"]["enum"]}
    guide = skill.parent / "references/workflows.md"
    combined = text + "\n" + guide.read_text()
    assert all("discord-server-admin:administering-discord" in schema["description"] for schema in schemas)
    mentioned = set(re.findall(r'action: ([a-z_]+)', combined))
    assert mentioned and mentioned <= actions
    assert {"inspect_capabilities", "inspect_hierarchy", "inspect_permissions",
            "create_thread", "send_message", "list_messages"} <= mentioned
    assert "references/workflows.md" in text


def test_tool_registration_remains_compatible_without_skill_api():
    plugin = _load_plugin_module()
    class LegacyContext:
        def __init__(self):
            self.tools = []
        def register_tool(self, **kwargs):
            self.tools.append(kwargs["name"])
    ctx = LegacyContext()
    plugin.register(ctx)
    assert ctx.tools == ["discord_channels", "discord_roles_members"]
