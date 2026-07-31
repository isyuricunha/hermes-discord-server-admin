"""Discord server administration for Hermes Agent.

Two tools, registered through Hermes's public plugin API
(``PluginContext.register_tool`` — see ``hermes_cli/plugins.py``). No
Hermes core files are patched.

- ``discord_channels`` — channels, categories, per-channel permission
  overwrites (RBAC), channel/category ordering, and webhooks.
- ``discord_roles_members`` — roles (name, color, permissions, hoist,
  mentionable, ordering), role assignment, invites, the audit log, and
  member management (nickname, timeout, kick, ban).

This complements (does not replace) Hermes's built-in ``discord`` /
``discord_admin`` tools, which cover read/message/thread/basic-role
operations already. This plugin fills the channel-CRUD and
role-CRUD/permission-overwrite gap tracked upstream at
https://github.com/NousResearch/hermes-agent/issues/22352 (still open
as of writing, two competing PRs unmerged) — built as a standalone
plugin rather than a core patch specifically so it survives
``hermes update``.

Security model
---------------
- The credential lives only in ``DISCORD_BOT_TOKEN`` (env). Never
  accepted from a tool call.
- **Destructive actions are deny-by-default.** ``delete_channel``,
  ``delete_role``, ``kick_member``, and ``ban_member`` only run when
  explicitly named in ``discord_server_admin.destructive_actions`` in
  config.yaml — an empty/unset list (the default) blocks all four,
  regardless of what the tool call asks for.
- Permission grants are validated against a fixed name→bit map
  (:data:`PERMISSION_BITS`) — a caller can request e.g.
  ``["manage_channels"]`` by name, but can't smuggle an arbitrary raw
  bitfield unless they explicitly pass ``raw_permissions`` (an int),
  which is logged distinctly so a reviewer can spot it.
- Every mutating action supports ``dry_run: true``, which returns the
  exact request that *would* be sent without calling the Discord API —
  useful for an agent (or the operator watching the transcript) to
  preview a bulk reorganization before committing to it.
- Rate limiting: on HTTP 429, the request is retried once after
  sleeping for Discord's own ``Retry-After`` value (bulk operations —
  e.g. reorganizing many channels — are the realistic trigger).
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DISCORD_API_BASE = "https://discord.com/api/v10"
_TIMEOUT = 15
_RESPONSE_BODY_MAX_BYTES = 1_000_000

_DESTRUCTIVE_ACTIONS = frozenset({"delete_channel", "delete_role", "kick_member", "ban_member"})

_CHANNEL_TYPES = {
    "text": 0, "voice": 2, "category": 4, "announcement": 5,
    "forum": 15, "stage": 13, "media": 16,
}
_CHANNEL_TYPE_NAMES = {v: k for k, v in _CHANNEL_TYPES.items()}

# Common Discord permission bit flags, by lowercase snake_case name.
# Not exhaustive (Discord has ~40) — covers what a server-organization
# or moderation task realistically needs. See
# https://discord.com/developers/docs/topics/permissions for the full list.
PERMISSION_BITS: Dict[str, int] = {
    "create_instant_invite": 1 << 0,
    "kick_members": 1 << 1,
    "ban_members": 1 << 2,
    "administrator": 1 << 3,
    "manage_channels": 1 << 4,
    "manage_guild": 1 << 5,
    "add_reactions": 1 << 6,
    "view_audit_log": 1 << 7,
    "view_channel": 1 << 10,
    "send_messages": 1 << 11,
    "manage_messages": 1 << 13,
    "embed_links": 1 << 14,
    "attach_files": 1 << 15,
    "read_message_history": 1 << 16,
    "mention_everyone": 1 << 17,
    "use_external_emojis": 1 << 18,
    "connect": 1 << 20,
    "speak": 1 << 21,
    "mute_members": 1 << 22,
    "deafen_members": 1 << 23,
    "move_members": 1 << 24,
    "manage_roles": 1 << 28,
    "manage_webhooks": 1 << 29,
    "send_messages_in_threads": 1 << 38,
}


# ---------------------------------------------------------------------------
# Config / env
# ---------------------------------------------------------------------------


def _load_config() -> Dict[str, Any]:
    """Read ``discord_server_admin`` from config.yaml. Never raises."""
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
        section = cfg.get("discord_server_admin") if isinstance(cfg, dict) else None
        return section if isinstance(section, dict) else {}
    except Exception as exc:
        logger.debug("discord-server-admin: could not load config: %s", exc)
        return {}


def _get_bot_token() -> Optional[str]:
    return os.environ.get("DISCORD_BOT_TOKEN", "").strip() or None


def _destructive_allowed(action: str) -> bool:
    if action not in _DESTRUCTIVE_ACTIONS:
        return True
    allowed = _load_config().get("destructive_actions")
    if isinstance(allowed, str):
        allowed = [a.strip() for a in allowed.split(",") if a.strip()]
    if not isinstance(allowed, list):
        return False
    return action in allowed


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class DiscordAPIError(Exception):
    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"Discord API error {status}: {body[:300]}")


def _discord_request(
    method: str,
    path: str,
    token: str,
    body: Optional[Dict[str, Any]] = None,
    _retried: bool = False,
) -> Any:
    url = f"{DISCORD_API_BASE}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": "hermes-discord-server-admin-plugin (https://github.com/Ryvexam/hermes-discord-server-admin-plugin)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            if resp.status == 204:
                return None
            raw = resp.read(_RESPONSE_BODY_MAX_BYTES + 1)
            if len(raw) > _RESPONSE_BODY_MAX_BYTES:
                raise DiscordAPIError(502, "response body too large")
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429 and not _retried:
            try:
                retry_after = float(exc.headers.get("Retry-After", "1"))
            except (TypeError, ValueError):
                retry_after = 1.0
            time.sleep(min(retry_after, 10.0))
            return _discord_request(method, path, token, body, _retried=True)
        error_body = ""
        try:
            error_body = exc.read(_RESPONSE_BODY_MAX_BYTES).decode("utf-8", errors="replace")
        except Exception:
            pass
        raise DiscordAPIError(exc.code, error_body) from exc


def _enrich_403(action: str, body: str) -> str:
    hints = {
        "create_channel": "MANAGE_CHANNELS", "update_channel": "MANAGE_CHANNELS",
        "delete_channel": "MANAGE_CHANNELS", "create_category": "MANAGE_CHANNELS",
        "set_channel_permission": "MANAGE_ROLES", "remove_channel_permission": "MANAGE_ROLES",
        "create_role": "MANAGE_ROLES", "update_role": "MANAGE_ROLES", "delete_role": "MANAGE_ROLES",
        "assign_role": "MANAGE_ROLES", "remove_role": "MANAGE_ROLES",
        "kick_member": "KICK_MEMBERS", "ban_member": "BAN_MEMBERS",
        "update_member": "MANAGE_NICKNAMES or MODERATE_MEMBERS",
    }
    hint = hints.get(action)
    if hint:
        return f"Missing permission {hint} (or role hierarchy — the bot's role must sit above any role it manages). Raw: {body}"
    return body


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def tool_result(**kwargs: Any) -> str:
    return json.dumps(kwargs, ensure_ascii=False)


def tool_error(message: str, **extra: Any) -> str:
    result = {"error": str(message)}
    result.update(extra)
    return json.dumps(result, ensure_ascii=False)


def _resolve_color(value: Any) -> Optional[int]:
    """Accept '#RRGGBB', 'RRGGBB', or an int; return Discord's int color."""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        s = value.strip().lstrip("#")
        try:
            return int(s, 16)
        except ValueError:
            return None
    return None


def _resolve_permissions(names: Optional[List[str]], raw: Optional[int]) -> Optional[str]:
    """Combine named permissions + an optional raw bitfield into a Discord permission string."""
    if raw is not None:
        try:
            bits = int(raw)
        except (TypeError, ValueError):
            bits = 0
        logger.info("discord-server-admin: raw_permissions used explicitly: %s", bits)
    else:
        bits = 0
    if names:
        for name in names:
            bit = PERMISSION_BITS.get(str(name).strip().lower())
            if bit:
                bits |= bit
    if raw is None and not names:
        return None
    return str(bits)


def _channel_summary(ch: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": ch.get("id"),
        "name": ch.get("name"),
        "type": _CHANNEL_TYPE_NAMES.get(ch.get("type"), ch.get("type")),
        "parent_id": ch.get("parent_id"),
        "position": ch.get("position"),
        "topic": ch.get("topic"),
    }


def _role_summary(role: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": role.get("id"),
        "name": role.get("name"),
        "color": f"#{role.get('color', 0):06x}",
        "hoist": role.get("hoist"),
        "mentionable": role.get("mentionable"),
        "permissions": role.get("permissions"),
        "position": role.get("position"),
    }


# ---------------------------------------------------------------------------
# discord_channels handlers
# ---------------------------------------------------------------------------


def _channels_handler(args: Dict[str, Any], **_kw: Any) -> str:
    action = str(args.get("action") or "").strip()
    token = _get_bot_token()
    if not token:
        return tool_error("DISCORD_BOT_TOKEN not set.")

    try:
        if action == "list_channels":
            channels = _discord_request("GET", f"/guilds/{args['guild_id']}/channels", token)
            return tool_result(success=True, channels=[_channel_summary(c) for c in channels])

        if action == "list_categories":
            channels = _discord_request("GET", f"/guilds/{args['guild_id']}/channels", token)
            cats = [c for c in channels if c.get("type") == 4]
            return tool_result(success=True, categories=[_channel_summary(c) for c in cats])

        if action == "list_channel_permissions":
            ch = _discord_request("GET", f"/channels/{args['channel_id']}", token)
            overwrites = ch.get("permission_overwrites", [])
            return tool_result(success=True, channel_id=args["channel_id"], overwrites=overwrites)

        if action == "create_category":
            body = {"name": args["name"], "type": 4}
            if args.get("position") is not None:
                body["position"] = args["position"]
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/guilds/{args['guild_id']}/channels", body=body)
            ch = _discord_request("POST", f"/guilds/{args['guild_id']}/channels", token, body)
            return tool_result(success=True, category=_channel_summary(ch))

        if action == "create_channel":
            ch_type = _CHANNEL_TYPES.get(str(args.get("type", "text")).lower())
            if ch_type is None:
                return tool_error(f"Unknown channel type {args.get('type')!r}. Valid: {list(_CHANNEL_TYPES)}")
            body: Dict[str, Any] = {"name": args["name"], "type": ch_type}
            for key, src in (
                ("parent_id", "category_id"), ("topic", "topic"), ("position", "position"),
                ("nsfw", "nsfw"), ("rate_limit_per_user", "slowmode_seconds"),
                ("bitrate", "bitrate"), ("user_limit", "user_limit"),
                ("default_auto_archive_duration", "default_auto_archive_duration"),
            ):
                if args.get(src) is not None:
                    body[key] = args[src]
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/guilds/{args['guild_id']}/channels", body=body)
            ch = _discord_request("POST", f"/guilds/{args['guild_id']}/channels", token, body)
            return tool_result(success=True, channel=_channel_summary(ch))

        if action == "update_channel":
            body = {}
            for key, src in (
                ("name", "name"), ("topic", "topic"), ("parent_id", "category_id"),
                ("position", "position"), ("nsfw", "nsfw"),
                ("rate_limit_per_user", "slowmode_seconds"), ("bitrate", "bitrate"),
                ("user_limit", "user_limit"),
                ("default_auto_archive_duration", "default_auto_archive_duration"),
            ):
                if src in args and args[src] is not None:
                    body[key] = args[src]
                elif src == "category_id" and "category_id" in args and args["category_id"] is None:
                    body["parent_id"] = None  # explicit un-categorize
            if not body:
                return tool_error(
                    "update_channel needs at least one of: name, topic, category_id, "
                    "position, nsfw, slowmode_seconds, bitrate, user_limit, "
                    "default_auto_archive_duration"
                )
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=f"/channels/{args['channel_id']}", body=body)
            ch = _discord_request("PATCH", f"/channels/{args['channel_id']}", token, body)
            return tool_result(success=True, channel=_channel_summary(ch))

        if action == "reorder_channels":
            positions = args.get("positions")
            if not isinstance(positions, list) or not positions:
                return tool_error("reorder_channels needs 'positions': [{id, position}, ...]")
            body = positions
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/channels", body=body)
            _discord_request("PATCH", f"/guilds/{args['guild_id']}/channels", token, body)
            return tool_result(success=True, message=f"Reordered {len(positions)} channel(s).")

        if action == "create_webhook":
            body = {"name": args["name"]}
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/channels/{args['channel_id']}/webhooks", body=body)
            wh = _discord_request("POST", f"/channels/{args['channel_id']}/webhooks", token, body)
            return tool_result(success=True, webhook={"id": wh.get("id"), "name": wh.get("name"), "url": f"https://discord.com/api/webhooks/{wh.get('id')}/{wh.get('token')}" if wh.get("token") else None})

        if action == "list_webhooks":
            hooks = _discord_request("GET", f"/channels/{args['channel_id']}/webhooks", token)
            return tool_result(success=True, webhooks=[{"id": h.get("id"), "name": h.get("name")} for h in hooks])

        if action == "delete_webhook":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/webhooks/{args['webhook_id']}")
            _discord_request("DELETE", f"/webhooks/{args['webhook_id']}", token)
            return tool_result(success=True, message=f"Webhook {args['webhook_id']} deleted.")

        if action == "archive_channel":
            prefix = args.get("prefix", "archive-")
            current = _discord_request("GET", f"/channels/{args['channel_id']}", token)
            new_name = current["name"] if current["name"].startswith(prefix) else f"{prefix}{current['name']}"
            body = {"name": new_name}
            if args.get("archive_category_id"):
                body["parent_id"] = args["archive_category_id"]
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=f"/channels/{args['channel_id']}", body=body, note="non-destructive: renamed + optionally moved, not deleted")
            ch = _discord_request("PATCH", f"/channels/{args['channel_id']}", token, body)
            return tool_result(success=True, archived=_channel_summary(ch))

        if action == "delete_channel":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/channels/{args['channel_id']}")
            if not _destructive_allowed("delete_channel"):
                return tool_error(
                    "delete_channel requires explicit opt-in: add 'delete_channel' to "
                    "discord_server_admin.destructive_actions in config.yaml. "
                    "Consider archive_channel instead (non-destructive)."
                )
            _discord_request("DELETE", f"/channels/{args['channel_id']}", token)
            return tool_result(success=True, message=f"Channel {args['channel_id']} deleted.")

        if action == "set_channel_permission":
            target_type = str(args.get("target_type", "role")).lower()
            type_id = 0 if target_type == "role" else 1
            allow = _resolve_permissions(args.get("allow"), args.get("raw_allow"))
            deny = _resolve_permissions(args.get("deny"), args.get("raw_deny"))
            body = {"id": args["target_id"], "type": type_id, "allow": allow or "0", "deny": deny or "0"}
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PUT", path=f"/channels/{args['channel_id']}/permissions/{args['target_id']}", body=body)
            _discord_request("PUT", f"/channels/{args['channel_id']}/permissions/{args['target_id']}", token, body)
            return tool_result(success=True, message=f"Permission overwrite set on channel {args['channel_id']} for {target_type} {args['target_id']}.")

        if action == "remove_channel_permission":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/channels/{args['channel_id']}/permissions/{args['target_id']}")
            _discord_request("DELETE", f"/channels/{args['channel_id']}/permissions/{args['target_id']}", token)
            return tool_result(success=True, message=f"Permission overwrite removed from channel {args['channel_id']} for {args['target_id']}.")

        return tool_error(f"Unknown discord_channels action: {action}")

    except KeyError as exc:
        return tool_error(f"Missing required argument: {exc}")
    except DiscordAPIError as exc:
        if exc.status == 403:
            return tool_error(_enrich_403(action, exc.body))
        return tool_error(f"Discord API error ({exc.status}): {exc.body[:500]}")
    except Exception as exc:
        return tool_error(f"discord_channels failed: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# discord_roles_members handlers
# ---------------------------------------------------------------------------


def _roles_members_handler(args: Dict[str, Any], **_kw: Any) -> str:
    action = str(args.get("action") or "").strip()
    token = _get_bot_token()
    if not token:
        return tool_error("DISCORD_BOT_TOKEN not set.")

    try:
        if action == "list_roles":
            roles = _discord_request("GET", f"/guilds/{args['guild_id']}/roles", token)
            return tool_result(success=True, roles=[_role_summary(r) for r in roles])

        if action == "reorder_roles":
            positions = args.get("positions")
            if not isinstance(positions, list) or not positions:
                return tool_error("reorder_roles needs 'positions': [{id, position}, ...]")
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/roles", body=positions)
            _discord_request("PATCH", f"/guilds/{args['guild_id']}/roles", token, positions)
            return tool_result(success=True, message=f"Reordered {len(positions)} role(s).")

        if action == "create_invite":
            body = {}
            for key in ("max_age", "max_uses"):
                if args.get(key) is not None:
                    body[key] = args[key]
            if args.get("temporary") is not None:
                body["temporary"] = bool(args["temporary"])
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/channels/{args['channel_id']}/invites", body=body)
            inv = _discord_request("POST", f"/channels/{args['channel_id']}/invites", token, body)
            return tool_result(success=True, invite={"code": inv.get("code"), "url": f"https://discord.gg/{inv.get('code')}"})

        if action == "list_invites":
            invites = _discord_request("GET", f"/guilds/{args['guild_id']}/invites", token)
            return tool_result(success=True, invites=[
                {"code": i.get("code"), "channel_id": (i.get("channel") or {}).get("id"), "uses": i.get("uses"), "max_uses": i.get("max_uses")}
                for i in invites
            ])

        if action == "revoke_invite":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/invites/{args['invite_code']}")
            _discord_request("DELETE", f"/invites/{args['invite_code']}", token)
            return tool_result(success=True, message=f"Invite {args['invite_code']} revoked.")

        if action == "list_audit_log":
            params = ""
            limit = args.get("limit")
            if limit:
                params = f"?limit={min(int(limit), 100)}"
            entries = _discord_request("GET", f"/guilds/{args['guild_id']}/audit-logs{params}", token)
            return tool_result(success=True, audit_log=entries.get("audit_log_entries", []) if isinstance(entries, dict) else entries)

        if action == "member_info":
            member = _discord_request("GET", f"/guilds/{args['guild_id']}/members/{args['user_id']}", token)
            return tool_result(success=True, member={
                "user_id": member.get("user", {}).get("id"),
                "username": member.get("user", {}).get("username"),
                "nick": member.get("nick"),
                "roles": member.get("roles"),
                "joined_at": member.get("joined_at"),
                "communication_disabled_until": member.get("communication_disabled_until"),
            })

        if action == "create_role":
            body: Dict[str, Any] = {"name": args["name"]}
            color = _resolve_color(args.get("color"))
            if color is not None:
                body["color"] = color
            perms = _resolve_permissions(args.get("permissions"), args.get("raw_permissions"))
            if perms is not None:
                body["permissions"] = perms
            if "hoist" in args:
                body["hoist"] = bool(args["hoist"])
            if "mentionable" in args:
                body["mentionable"] = bool(args["mentionable"])
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/guilds/{args['guild_id']}/roles", body=body)
            role = _discord_request("POST", f"/guilds/{args['guild_id']}/roles", token, body)
            return tool_result(success=True, role=_role_summary(role))

        if action == "update_role":
            body = {}
            if args.get("name") is not None:
                body["name"] = args["name"]
            color = _resolve_color(args.get("color"))
            if color is not None:
                body["color"] = color
            perms = _resolve_permissions(args.get("permissions"), args.get("raw_permissions"))
            if perms is not None:
                body["permissions"] = perms
            if "hoist" in args:
                body["hoist"] = bool(args["hoist"])
            if "mentionable" in args:
                body["mentionable"] = bool(args["mentionable"])
            if not body:
                return tool_error("update_role needs at least one of: name, color, permissions, hoist, mentionable")
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/roles/{args['role_id']}", body=body)
            role = _discord_request("PATCH", f"/guilds/{args['guild_id']}/roles/{args['role_id']}", token, body)
            return tool_result(success=True, role=_role_summary(role))

        if action == "delete_role":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/guilds/{args['guild_id']}/roles/{args['role_id']}")
            if not _destructive_allowed("delete_role"):
                return tool_error(
                    "delete_role requires explicit opt-in: add 'delete_role' to "
                    "discord_server_admin.destructive_actions in config.yaml."
                )
            _discord_request("DELETE", f"/guilds/{args['guild_id']}/roles/{args['role_id']}", token)
            return tool_result(success=True, message=f"Role {args['role_id']} deleted.")

        if action == "assign_role":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PUT", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}")
            _discord_request("PUT", f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}", token)
            return tool_result(success=True, message=f"Role {args['role_id']} assigned to {args['user_id']}.")

        if action == "remove_role":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}")
            _discord_request("DELETE", f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}", token)
            return tool_result(success=True, message=f"Role {args['role_id']} removed from {args['user_id']}.")

        if action == "update_member":
            body = {}
            if args.get("nickname") is not None:
                body["nick"] = args["nickname"]
            if args.get("timeout_minutes") is not None:
                minutes = float(args["timeout_minutes"])
                if minutes <= 0:
                    body["communication_disabled_until"] = None
                else:
                    until = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + minutes * 60))
                    body["communication_disabled_until"] = until
            if not body:
                return tool_error("update_member needs at least one of: nickname, timeout_minutes")
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}", body=body)
            _discord_request("PATCH", f"/guilds/{args['guild_id']}/members/{args['user_id']}", token, body)
            return tool_result(success=True, message=f"Member {args['user_id']} updated.")

        if action == "kick_member":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}")
            if not _destructive_allowed("kick_member"):
                return tool_error(
                    "kick_member requires explicit opt-in: add 'kick_member' to "
                    "discord_server_admin.destructive_actions in config.yaml."
                )
            _discord_request("DELETE", f"/guilds/{args['guild_id']}/members/{args['user_id']}", token)
            return tool_result(success=True, message=f"Member {args['user_id']} kicked.")

        if action == "ban_member":
            body = {}
            if args.get("delete_message_seconds") is not None:
                body["delete_message_seconds"] = min(int(args["delete_message_seconds"]), 604800)
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PUT", path=f"/guilds/{args['guild_id']}/bans/{args['user_id']}", body=body)
            if not _destructive_allowed("ban_member"):
                return tool_error(
                    "ban_member requires explicit opt-in: add 'ban_member' to "
                    "discord_server_admin.destructive_actions in config.yaml."
                )
            _discord_request("PUT", f"/guilds/{args['guild_id']}/bans/{args['user_id']}", token, body or None)
            return tool_result(success=True, message=f"Member {args['user_id']} banned.")

        return tool_error(f"Unknown discord_roles_members action: {action}")

    except KeyError as exc:
        return tool_error(f"Missing required argument: {exc}")
    except DiscordAPIError as exc:
        if exc.status == 403:
            return tool_error(_enrich_403(action, exc.body))
        return tool_error(f"Discord API error ({exc.status}): {exc.body[:500]}")
    except Exception as exc:
        return tool_error(f"discord_roles_members failed: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

_CHANNELS_SCHEMA = {
    "name": "discord_channels",
    "description": (
        "Manage Discord channels, categories, permission overwrites (RBAC), webhooks, and "
        "channel ordering. Actions: list_channels(guild_id), list_categories(guild_id), "
        "create_category(guild_id, name), create_channel(guild_id, name, type), "
        "update_channel(channel_id, ...) [name/topic/category_id/position/nsfw/"
        "slowmode_seconds/bitrate/user_limit/default_auto_archive_duration], "
        "archive_channel(channel_id) [non-destructive: renames + optionally moves, does not "
        "delete], delete_channel(channel_id) [requires config opt-in], "
        "reorder_channels(guild_id, positions:[{id,position}]), "
        "set_channel_permission(channel_id, target_id, target_type, allow, deny), "
        "remove_channel_permission(channel_id, target_id), list_channel_permissions(channel_id), "
        "create_webhook(channel_id, name), list_webhooks(channel_id), delete_webhook(webhook_id). "
        "Every mutating action accepts dry_run:true to preview without executing."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "list_channels", "list_categories", "list_channel_permissions",
                    "create_category", "create_channel", "update_channel",
                    "archive_channel", "delete_channel", "reorder_channels",
                    "set_channel_permission", "remove_channel_permission",
                    "create_webhook", "list_webhooks", "delete_webhook",
                ],
            },
            "guild_id": {"type": "string"},
            "channel_id": {"type": "string"},
            "name": {"type": "string"},
            "type": {"type": "string", "enum": list(_CHANNEL_TYPES.keys())},
            "category_id": {"type": ["string", "null"]},
            "topic": {"type": "string"},
            "position": {"type": "integer"},
            "nsfw": {"type": "boolean"},
            "slowmode_seconds": {"type": "integer", "description": "rate_limit_per_user, 0-21600"},
            "bitrate": {"type": "integer", "description": "Voice channel bitrate in bps"},
            "user_limit": {"type": "integer", "description": "Voice channel max occupants, 0 = unlimited"},
            "default_auto_archive_duration": {"type": "integer", "enum": [60, 1440, 4320, 10080]},
            "archive_category_id": {"type": "string"},
            "prefix": {"type": "string"},
            "positions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}, "position": {"type": "integer"}},
                    "required": ["id", "position"],
                },
            },
            "target_id": {"type": "string"},
            "target_type": {"type": "string", "enum": ["role", "member"]},
            "allow": {"type": "array", "items": {"type": "string"}},
            "deny": {"type": "array", "items": {"type": "string"}},
            "raw_allow": {"type": "integer"},
            "raw_deny": {"type": "integer"},
            "webhook_id": {"type": "string"},
            "dry_run": {"type": "boolean"},
        },
        "required": ["action"],
    },
}

_ROLES_MEMBERS_SCHEMA = {
    "name": "discord_roles_members",
    "description": (
        "Manage Discord roles (name, color, permissions, hoist, mentionable, ordering), "
        "invites, the audit log, and members (nickname, timeout, role assignment, kick, ban). "
        "Actions: list_roles(guild_id), create_role(guild_id, name, color, permissions), "
        "update_role(guild_id, role_id, ...), delete_role(guild_id, role_id) [requires config "
        "opt-in], reorder_roles(guild_id, positions:[{id,position}]), "
        "assign_role(guild_id, user_id, role_id), remove_role(guild_id, user_id, role_id), "
        "create_invite(channel_id, max_age, max_uses, temporary), list_invites(guild_id), "
        "revoke_invite(invite_code), list_audit_log(guild_id, limit), "
        "member_info(guild_id, user_id), update_member(guild_id, user_id, nickname, "
        "timeout_minutes), kick_member(guild_id, user_id) [requires config opt-in], "
        "ban_member(guild_id, user_id) [requires config opt-in]. "
        "Every mutating action accepts dry_run:true to preview without executing."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "list_roles", "reorder_roles", "member_info",
                    "create_role", "update_role", "delete_role",
                    "assign_role", "remove_role",
                    "create_invite", "list_invites", "revoke_invite", "list_audit_log",
                    "update_member", "kick_member", "ban_member",
                ],
            },
            "guild_id": {"type": "string"},
            "channel_id": {"type": "string"},
            "role_id": {"type": "string"},
            "user_id": {"type": "string"},
            "name": {"type": "string"},
            "color": {"type": "string", "description": "Hex color, e.g. '#5865F2'"},
            "permissions": {"type": "array", "items": {"type": "string"}},
            "raw_permissions": {"type": "integer"},
            "hoist": {"type": "boolean"},
            "mentionable": {"type": "boolean"},
            "positions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}, "position": {"type": "integer"}},
                    "required": ["id", "position"],
                },
            },
            "max_age": {"type": "integer", "description": "Invite lifetime in seconds, 0 = never expires"},
            "max_uses": {"type": "integer", "description": "0 = unlimited"},
            "temporary": {"type": "boolean"},
            "invite_code": {"type": "string"},
            "limit": {"type": "integer", "description": "Audit log entries to return, max 100"},
            "nickname": {"type": "string"},
            "timeout_minutes": {"type": "number", "description": "0 clears an existing timeout"},
            "reason": {"type": "string"},
            "delete_message_seconds": {"type": "integer"},
            "dry_run": {"type": "boolean"},
        },
        "required": ["action"],
    },
}


def register(ctx: Any) -> None:
    """Plugin entry point — register both Discord admin tools."""
    ctx.register_tool(
        name="discord_channels",
        toolset="discord_channels",
        schema=_CHANNELS_SCHEMA,
        handler=_channels_handler,
        requires_env=["DISCORD_BOT_TOKEN"],
        emoji="🗂️",
        description="Discord channels, categories, and permission overwrites",
    )
    ctx.register_tool(
        name="discord_roles_members",
        toolset="discord_roles_members",
        schema=_ROLES_MEMBERS_SCHEMA,
        handler=_roles_members_handler,
        requires_env=["DISCORD_BOT_TOKEN"],
        emoji="🎭",
        description="Discord roles and member management",
    )
