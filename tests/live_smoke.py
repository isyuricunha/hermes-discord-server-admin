"""Opt-in read-only integration smoke test against an authorized Discord guild.

Run in a Python environment that can import Hermes, with DISCORD_BOT_TOKEN
provided securely by the operator. No Discord mutations or raw response dumps.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

ACTIONS = (
    "get_guild", "list_roles", "inspect_permissions", "inspect_hierarchy", "inspect_capabilities",
    "list_automod_rules", "list_scheduled_events", "list_bans",
    "audit_server_security", "analyze_server", "export_server_structure",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guild-id", required=True, help="Guild you are authorized to inspect")
    args = parser.parse_args()
    if not args.guild_id.isascii() or not args.guild_id.isdecimal() or not 0 < int(args.guild_id) < 2**64:
        parser.error("A valid Discord guild ID is required.")
    if not os.environ.get("DISCORD_BOT_TOKEN"):
        parser.error("DISCORD_BOT_TOKEN must be available in the environment.")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "discord_admin_live_smoke", root / "__init__.py", submodule_search_locations=[str(root)]
    )
    plugin = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = plugin
    spec.loader.exec_module(plugin)
    original = plugin._discord_request

    def readonly(method, path, *args, **kwargs):
        if method != "GET":
            raise RuntimeError("Live smoke test refuses mutations.")
        return original(method, path, *args, **kwargs)

    plugin._discord_request = readonly
    discovery = json.loads(plugin._roles_members_handler({"action": "list_guilds"}))
    ok = discovery.get("success") is True and discovery.get("complete") is True and any(
        g.get("id") == args.guild_id for g in discovery.get("guilds", []))
    print(json.dumps({"action": "list_guilds", "passed": ok, "count": discovery.get("count"),
                      "complete": discovery.get("complete")}), flush=True)
    passed = int(ok)
    for action in ACTIONS:
        start = time.monotonic()
        try:
            result = json.loads(plugin._roles_members_handler({"action": action, "guild_id": args.guild_id}))
            ok = result.get("success") is True and result.get("complete") is not False
            report = {"action": action, "passed": ok, "http_status": result.get("http_status"),
                      "discord_code": result.get("discord_code"), "complete": result.get("complete")}
        except Exception as exc:
            ok = False
            report = {"action": action, "passed": False, "exception_type": type(exc).__name__}
        report["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        print(json.dumps(report), flush=True)
        passed += int(ok)
    print(json.dumps({"passed": passed, "total": len(ACTIONS) + 1}))
    return 0 if passed == len(ACTIONS) + 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
