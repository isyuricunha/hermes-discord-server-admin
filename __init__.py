"""Discord server administration for Hermes Agent.

Two tools, registered through Hermes's public plugin API
(``PluginContext.register_tool`` — see ``hermes_cli/plugins.py``). No
Hermes core files are patched.

- ``discord_channels`` — channels, categories, per-channel permission
  overwrites (RBAC), channel/category ordering, webhooks, and messages
  (send/edit/delete, with optional file/image attachment and replies).
- ``discord_roles_members`` — roles (name, color, permissions, hoist,
  mentionable, ordering), role assignment, invites, the audit log, and
  member management (nickname, timeout, kick, ban).

This complements (does not replace) Hermes's built-in ``discord`` /
``discord_admin`` tools, which cover read/message/thread/basic-role
operations already. The plugin extends server administration through Hermes public APIs.

Security model
---------------
- The credential lives only in ``DISCORD_BOT_TOKEN`` (env). Never
  accepted from a tool call.
- **Destructive actions are deny-by-default.** ``delete_channel``,
  ``delete_role``, ``kick_member``, ``ban_member``, and ``bulk_delete_messages`` only run when
  explicitly named in ``discord_server_admin.destructive_actions`` in
  config.yaml — an empty/unset list (the default) blocks these five actions,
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
  waiting the Discord-provided delay, if it is at most 10 seconds.
"""

from __future__ import annotations

import json
import logging
import math
import re
import stat
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from pathlib import Path
from typing import Any, Dict, List, Optional

from .rate_limits import RateLimits
from .permissions import PERMISSION_BITS, decode_permissions
from .scope import ACTIONS as SCOPED_ACTIONS, READ_ACTIONS, Scope, ScopeError, is_snowflake as _is_snowflake
from .hierarchy import Hierarchy, HierarchyError, HierarchyBlocked, PREFLIGHT_ACTIONS
from .capabilities import discover, CapabilityError
from .guilds import list_guilds, get_guild, GuildError
from .thread_management import ACTIONS as THREAD_ACTIONS, execute as manage_thread, ThreadError
from .forums import ACTIONS as FORUM_ACTIONS, execute as manage_forum, ForumError, ForumWriteUnconfirmed
from .embeds import validate_embeds, embed_schema, EmbedError
from .attachments import upload_paths, metadata as attachment_metadata, AttachmentError
from .admin_common import AdminError, uncertain as admin_uncertain
from .automod import ACTIONS as AUTOMOD_ACTIONS, READ as AUTOMOD_READ, execute as manage_automod
from .scheduled_events import ACTIONS as EVENT_ACTIONS, READ as EVENT_READ, execute as manage_event
from .reporting import ACTIONS as REPORT_ACTIONS, execute as report_server
from .structure import ACTIONS as STRUCTURE_ACTIONS, execute as manage_structure
from .approvals import (ApprovalDecision, approval_error, request_native_approval, elevated, role_evidence,
                        description as approval_description)
from .moderation import (GUILD_ACTIONS as BAN_ACTIONS, CHANNEL_ACTIONS as MOD_CHANNEL_ACTIONS,
                         guild_execute as manage_bans, channel_execute as manage_moderation)

logger = logging.getLogger(__name__)
_rate_limits = RateLimits(clock=time.monotonic)

DISCORD_API_BASE = "https://discord.com/api/v10"


def _plugin_version() -> str:
    try:
        manifest = Path(__file__).with_name("plugin.yaml").read_text(encoding="utf-8")
    except OSError:
        return "0.0.0"
    match = re.search(r"(?m)^version: ([0-9]+[.][0-9]+[.][0-9]+(?:[-+][a-zA-Z0-9.-]+)?)$", manifest)
    return match.group(1) if match else "0.0.0"


_USER_AGENT = f"DiscordBot (https://github.com/isyuricunha/hermes-discord-server-admin, {_plugin_version()})"
_TIMEOUT = 15
_RESPONSE_BODY_MAX_BYTES = 1_000_000
_MAX_TOTAL_UPLOAD_BYTES = 20 * 1024 * 1024
_MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # conservative; default bot upload cap is higher but varies by server boost tier

_DESTRUCTIVE_ACTIONS = frozenset({"delete_channel", "delete_role", "kick_member", "ban_member", "bulk_delete_messages"})

_CHANNEL_TYPES = {
    "text": 0, "voice": 2, "category": 4, "announcement": 5,
    "forum": 15, "stage": 13, "media": 16,
}
_CHANNEL_TYPE_NAMES = {v: k for k, v in _CHANNEL_TYPES.items()}
_THREAD_TYPE_NAMES = {10: "announcement_thread", 11: "public_thread", 12: "private_thread"}
_REQUIRE_THREAD_TAG = 1 << 4



# ---------------------------------------------------------------------------
# Config / env
# ---------------------------------------------------------------------------


def _load_config() -> Dict[str, Any]:
    """Read operator configuration; never silently discard invalid policies."""
    from hermes_cli.config import load_config

    cfg = load_config()
    if not isinstance(cfg, dict):
        raise InputValidationError("Invalid Hermes configuration.")
    section = cfg.get("discord_server_admin", {})
    if not isinstance(section, dict):
        raise InputValidationError("Invalid discord_server_admin configuration.")
    return section


def _get_bot_token() -> Optional[str]:
    """Use Hermes' profile-aware credential resolver when available."""
    try:
        from agent.secret_scope import get_secret
    except ModuleNotFoundError as exc:
        # Older Hermes and standalone tests have no scope module.
        # Never fall back on a scoped miss or a resolver/import failure.
        if exc.name not in ("agent", "agent.secret_scope"):
            raise
        value = os.environ.get("DISCORD_BOT_TOKEN")
    else:
        value = get_secret("DISCORD_BOT_TOKEN")
    return (value or "").strip() or None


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


class AdminWriteUnconfirmed(Exception):
    def __init__(self, status=None):
        self.status = status


class InputValidationError(ValueError):
    """A local input error whose message is safe to return to the caller."""


class DiscordAPIError(Exception):
    def __init__(self, status: int, body: str, retry_after: float | None = None):
        self.status = status
        self.body = body
        self.retry_after = retry_after
        super().__init__(f"Discord API error {status}")


_MAX_RETRY_WAIT = 10.0


def _read_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read(_RESPONSE_BODY_MAX_BYTES).decode("utf-8", errors="replace")
    except (OSError, TypeError, AttributeError, ValueError, HTTPException):
        return ""


def _retry_delay(headers: Any, body: str) -> float | None:
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        payload = {}
    candidates = [headers.get("Retry-After") if headers else None,
                  payload.get("retry_after") if isinstance(payload, dict) else None]
    delays = []
    for value in candidates:
        try:
            if isinstance(value, bool):
                continue
            delay = float(value)
            if math.isfinite(delay) and delay >= 0:
                delays.append(delay)
        except (TypeError, ValueError, OverflowError):
            continue
    return max(delays) if delays else None


class _RejectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _urlopen(req: urllib.request.Request, *, timeout: int):
    # The authenticated API has a fixed origin. Never follow redirects.
    return urllib.request.build_opener(_RejectRedirect()).open(req, timeout=timeout)


def _execute_request(req: urllib.request.Request, *, retried: bool = False) -> Any:
    with _rate_limits.lock:
        delay = _rate_limits.delay(req)
        if delay > _MAX_RETRY_WAIT:
            raise DiscordAPIError(429, "", retry_after=delay)
        if delay:
            time.sleep(delay)
        return _execute_admitted_request(req, retried=retried)


def _execute_admitted_request(req: urllib.request.Request, *, retried: bool = False) -> Any:
    try:
        with _urlopen(req, timeout=_TIMEOUT) as resp:
            _rate_limits.observe(req, getattr(resp, "headers", None))
            if resp.status == 204:
                return None
            raw = resp.read(_RESPONSE_BODY_MAX_BYTES + 1)
            if len(raw) > _RESPONSE_BODY_MAX_BYTES:
                raise DiscordAPIError(502, "response body too large")
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = _read_error_body(exc)
            delay = _retry_delay(exc.headers, body) if exc.code == 429 else None
            if exc.code == 429:
                try:
                    payload = json.loads(body)
                except (ValueError, TypeError):
                    payload = {}
                globally_limited = (
                    (isinstance(payload, dict) and payload.get("global") is True)
                    or (exc.headers is not None and (
                        exc.headers.get("X-RateLimit-Global") == "true"
                        or exc.headers.get("X-RateLimit-Scope") == "global"
                    ))
                )
                _rate_limits.observe(req, exc.headers, retry_after=delay,
                                     globally_limited=globally_limited)
        finally:
            exc.close()
        if not retried and delay is not None:
            wait = max(delay, _rate_limits.delay(req))
            if wait <= _MAX_RETRY_WAIT:
                time.sleep(wait)
                return _execute_admitted_request(req, retried=True)
        if exc.code == 429 and delay is not None:
            delay = max(delay, _rate_limits.delay(req))
        raise DiscordAPIError(exc.code, body, retry_after=delay) from exc


def _discord_request(
    method: str,
    path: str,
    token: str,
    body: Optional[Dict[str, Any]] = None,
    _retried: bool = False,
    *, reason: str | None = None,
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
            "User-Agent": _USER_AGENT,
        },
    )
    if reason is not None:
        req.add_header("X-Audit-Log-Reason", urllib.parse.quote(reason, safe=""))
    return _execute_request(req, retried=_retried)


def _resolve_upload_path(file_path: str) -> str:
    """Apply an optional operator-owned restriction to local attachments."""
    config = _load_config()
    if "upload_roots" not in config:
        return file_path
    roots = config["upload_roots"]
    if not isinstance(roots, list) or not all(isinstance(root, str) and root.strip() for root in roots):
        raise InputValidationError("upload_roots must be a list of directory paths.")
    try:
        target = Path(file_path).resolve(strict=True)
        allowed = [Path(root).expanduser().resolve(strict=True) for root in roots]
    except (OSError, RuntimeError, ValueError):
        raise InputValidationError("Attachment or configured upload root cannot be resolved.") from None
    if not all(root.is_dir() for root in allowed):
        raise InputValidationError("upload_roots entries must be existing directories.")
    if not any(target.is_relative_to(root) for root in allowed):
        raise InputValidationError("Attachment is outside the configured upload_roots.")
    return str(target)


def _read_attachment(file_path: str, remaining: int) -> bytes:
    filename = os.path.basename(file_path)
    if not filename or any(ord(char) < 32 or ord(char) == 127 for char in filename):
        raise InputValidationError("Attachment filename contains invalid control characters.")
    resolved_path = _resolve_upload_path(file_path)
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(resolved_path, flags)
    with os.fdopen(fd, "rb") as fh:
        metadata = os.fstat(fh.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise InputValidationError("Attachment must be a regular file.")
        if metadata.st_size > _MAX_UPLOAD_BYTES:
            raise InputValidationError(f"File is {metadata.st_size} bytes, exceeds the {_MAX_UPLOAD_BYTES}-byte upload cap.")
        if metadata.st_size > remaining:
            raise InputValidationError("Combined attachments exceed the total upload cap.")
        file_bytes = fh.read(min(_MAX_UPLOAD_BYTES, remaining) + 1)
        if len(file_bytes) > _MAX_UPLOAD_BYTES:
            raise InputValidationError(f"File exceeds the {_MAX_UPLOAD_BYTES}-byte upload cap.")
    if len(file_bytes) > remaining:
        raise InputValidationError("Combined attachments exceed the total upload cap.")
    return file_bytes


def _discord_upload_file(method: str, path: str, token: str, payload: Dict[str, Any], file_path: str) -> Any:
    return _discord_upload_files(method, path, token, payload, [file_path])


def _discord_upload_files(method: str, path: str, token: str, payload: Dict[str, Any], file_paths: list[str]) -> Any:
    with _rate_limits.lock:
        return _upload_files_locked(method, path, token, payload, file_paths)


def _upload_files_locked(method: str, path: str, token: str, payload: Dict[str, Any], file_paths: list[str]) -> Any:
    import mimetypes
    import uuid

    paths = upload_paths({"file_paths": file_paths})
    attachments = attachment_metadata(paths)
    payload = {**payload, "attachments": attachments}
    boundary = uuid.uuid4().hex
    parts = [
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="payload_json"\r\n'
            "Content-Type: application/json\r\n\r\n"
            f"{json.dumps(payload)}\r\n"
        ).encode("utf-8")
    ]
    remaining = _MAX_TOTAL_UPLOAD_BYTES
    for entry, file_path in zip(attachments, paths):
        filename = entry["filename"]
        data = _read_attachment(file_path, remaining)
        remaining -= len(data)
        header_filename = filename.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"')
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        parts.extend((
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files[{entry["id"]}]"; filename="{header_filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8"),
            data,
            b"\r\n",
        ))
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    if sum(map(len, parts)) > 25 * 1024 * 1024:
        raise InputValidationError("Multipart request exceeds Discord's 25 MiB request limit.")
    data = b"".join(parts)
    del parts
    req = urllib.request.Request(
        f"{DISCORD_API_BASE}{path}", data=data, method=method,
        headers={"Authorization": f"Bot {token}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}",
                 "User-Agent": _USER_AGENT},
    )
    return _execute_request(req)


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
    if action in ("get_message", "list_messages"):
        return "Discord denied message access. Check VIEW_CHANNEL, READ_MESSAGE_HISTORY and channel/thread membership."
    hint = hints.get(action)
    if hint:
        return f"Missing permission {hint} (or role hierarchy: the bot's role must sit above any role it manages)."
    return "Discord denied the request. Check the bot's permissions and role hierarchy."

def _public_api_error(action: str, exc: DiscordAPIError) -> str:
    try:
        payload = json.loads(exc.body)
    except (TypeError, ValueError):
        payload = {}
    code = payload.get("code") if isinstance(payload, dict) else None
    details: dict[str, Any] = {"http_status": exc.status}
    if type(code) is int:
        details["discord_code"] = code
    if exc.status == 429:
        details["retry_after"] = exc.retry_after
        return tool_error("Discord rate limit reached. Wait before retrying.", **details)
    if exc.status == 403:
        return tool_error(_enrich_403(action, ""), **details)
    return tool_error(f"Discord API error ({exc.status}).", **details)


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
    if type(value) is int and 0 <= value <= 0xFFFFFF:
        return value
    if isinstance(value, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", value.strip()):
        return int(value.strip().lstrip("#"), 16)
    raise InputValidationError("color must be a six-digit hex color or integer from 0 to 16777215.")


def _resolve_permissions(names: Optional[List[str]], raw: Optional[int]) -> Optional[str]:
    """Combine named permissions + an optional raw bitfield into a Discord permission string."""
    if raw is not None:
        if type(raw) is not int or raw < 0:
            raise InputValidationError("Raw permissions must be a non-negative integer.")
        bits = raw
        logger.info("discord-server-admin: raw permission bitfield used explicitly: %s", bits)
    else:
        bits = 0
    if names is not None:
        if not isinstance(names, list):
            raise InputValidationError("Named permissions must be a list.")
        for name in names:
            if not isinstance(name, str) or name.strip().lower() not in PERMISSION_BITS:
                raise InputValidationError("Unknown permission name; use a supported name or explicit raw bitfield.")
            bits |= PERMISSION_BITS[name.strip().lower()]
    if raw is None and names is None:
        return None
    return str(bits)


def _validated_overwrites(value: Any) -> list[dict[str, Any]]:
    """Normalize exact Discord overwrite objects; never infer missing permissions."""
    if not isinstance(value, list) or len(value) > 100:
        raise InputValidationError("permission_overwrites must be an explicit list of up to 100 entries.")
    result = []
    seen = set()
    for row in value:
        if (not isinstance(row, dict) or set(row) != {"id", "type", "allow", "deny"}
                or not _is_snowflake(row["id"]) or type(row["type"]) is not int
                or row["type"] not in (0, 1) or row["id"] in seen):
            raise InputValidationError("Each permission overwrite needs a unique ID, type 0 or 1, and allow/deny strings.")
        for field in ("allow", "deny"):
            bits = row[field]
            if not isinstance(bits, str) or not 1 <= len(bits) <= 128 or not bits.isascii() or not bits.isdecimal():
                raise InputValidationError("Permission overwrite bitfields must be non-negative decimal strings.")
        allow, deny = int(row["allow"]), int(row["deny"])
        if allow & deny:
            raise InputValidationError("Permission overwrite allow and deny cannot overlap.")
        seen.add(row["id"])
        result.append({"id": row["id"], "type": row["type"], "allow": str(allow), "deny": str(deny)})
    return result


def _overwrite_signature(value):
    return sorted((row["id"], row["type"], row["allow"], row["deny"]) for row in _validated_overwrites(value))


def _recreate_args(channel):
    """A point-in-time, same-guild definition of supported creation fields."""
    kind = _CHANNEL_TYPE_NAMES.get(channel.get("type"))
    if kind is None:
        return None
    try:
        result = {"action": "create_channel", "guild_id": channel["guild_id"],
                  "name": channel["name"], "type": kind,
                  "category_id": channel.get("parent_id"),
                  "permission_overwrites": _validated_overwrites(channel.get("permission_overwrites"))}
        # Copy only fields accepted by the guild channel creation endpoint
        # and supported by this tool, never messages or response-only IDs.
        for field in ("position", "nsfw"):
            if channel.get(field) is not None:
                result[field] = channel[field]
        if kind in ("text", "announcement", "forum", "media") and channel.get("topic") is not None:
            result["topic"] = channel["topic"]
        if kind in ("text", "voice", "stage", "forum", "media") and channel.get("rate_limit_per_user") is not None:
            result["slowmode_seconds"] = channel["rate_limit_per_user"]
        if kind in ("voice", "stage"):
            for field in ("bitrate", "user_limit"):
                if channel.get(field) is not None:
                    result[field] = channel[field]
        if kind in ("text", "announcement", "forum", "media") and channel.get("default_auto_archive_duration") is not None:
            result["default_auto_archive_duration"] = channel["default_auto_archive_duration"]
        _validate_target_ids(result)
        _validate_common_fields(result)
        if kind == "voice" and result.get("user_limit", 0) > 99:
            return None
        return result
    except (KeyError, InputValidationError):
        return None


def _authorize_creation_overwrites(policy, args):
    if ("permission_overwrites" in args and policy.actions is not None
            and "set_channel_permission" not in policy.actions):
        raise ScopeError("Administrative scope denies explicit channel permission overwrites.")


def _create_with_overwrites(args, body, token, result_key):
    """Verify explicit ACL creation without a second mutation or blind retry."""
    guild = args["guild_id"]
    expected = _overwrite_signature(body["permission_overwrites"])
    path = f"/guilds/{guild}/channels"
    try:
        channel = _discord_request("POST", path, token, body)
    except DiscordAPIError as exc:
        if exc.status < 500:
            raise
        return tool_error("Discord did not confirm channel creation. Inspect the guild before retrying.",
                          http_status=exc.status, retry_safe=False)
    except (OSError, HTTPException, json.JSONDecodeError, UnicodeError):
        return tool_error("Discord did not confirm channel creation. Inspect the guild before retrying.",
                          retry_safe=False)
    if (not isinstance(channel, dict) or not _is_snowflake(channel.get("id"))
            or channel.get("guild_id", guild) != guild):
        return tool_error("Discord did not confirm the created channel. Inspect the guild before retrying.", retry_safe=False)
    cid = channel["id"]
    try:
        actual = _read_guild_channel(cid, token)
        if (actual["guild_id"] != guild or actual["type"] != body["type"]
                or ("category_id" in args and actual.get("parent_id") != args["category_id"])
                or _overwrite_signature(actual.get("permission_overwrites")) != expected):
            raise InputValidationError("Channel permission readback mismatch.")
    except (DiscordAPIError, OSError, HTTPException, ValueError, UnicodeError):
        return tool_error("Channel creation returned an ID, but the requested permissions could not be verified. Inspect that channel; do not create another.",
                          channel_id=cid, retry_safe=False, permission_overwrites_verified=False)
    return tool_result(success=True, **{result_key: _channel_summary(actual)},
                       permission_overwrites_verified=True, recreate_args=_recreate_args(actual))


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


def _read_guild_channel(channel_id: str, token: str) -> dict[str, Any]:
    channel = _discord_request("GET", f"/channels/{channel_id}", token)
    if (
        not isinstance(channel, dict)
        or channel.get("id") != channel_id
        or not _is_snowflake(channel.get("guild_id"))
        or type(channel.get("type")) is not int
    ):
        raise InputValidationError("Unverified Discord guild channel response.")
    return channel


def _requires_thread_tag(channel: dict[str, Any]) -> bool:
    flags = channel.get("flags", 0)
    return isinstance(flags, int) and bool(flags & _REQUIRE_THREAD_TAG)


def _available_thread_tags(channel: dict[str, Any]) -> list[dict[str, Any]]:
    tags = channel.get("available_tags")
    if not isinstance(tags, list):
        return []
    return [tag for tag in tags if isinstance(tag, dict) and _is_snowflake(tag.get("id"))]


def _get_channel(args: dict[str, Any], token: str) -> str:
    channel_id = args.get("channel_id")
    if not _is_snowflake(channel_id):
        return tool_error("get_channel requires a Discord snowflake string for channel_id.")
    channel = _read_guild_channel(channel_id, token)
    summary = _channel_summary(channel)
    summary["type"] = _THREAD_TYPE_NAMES.get(channel["type"], summary["type"])
    summary["guild_id"] = channel["guild_id"]
    if channel["type"] in (10, 11, 12):
        metadata = channel.get("thread_metadata")
        if isinstance(metadata, dict):
            summary["thread_metadata"] = {
                key: metadata[key] for key in ("archived", "locked", "archive_timestamp",
                    "auto_archive_duration", "invitable") if key in metadata
            }
        summary["applied_tags"] = channel.get("applied_tags", [])
        summary["slowmode_seconds"] = channel.get("rate_limit_per_user")
    if summary["type"] in ("forum", "media"):
        summary["available_tags"] = _available_thread_tags(channel)
        summary["requires_tag"] = _requires_thread_tag(channel)
        for field in ("default_sort_order", "default_forum_layout", "default_reaction_emoji",
                      "default_thread_rate_limit_per_user"):
            if field in channel:
                summary[field] = channel[field]
    recreation = _recreate_args(channel)
    return tool_result(success=True, channel=summary, recreate_args=recreation,
        recreate_note=("Supported point-in-time structure and explicit permission overwrites only; "
                       "not message history, integrations, or unsupported channel settings.")
        if recreation is not None else "No verified recreation definition; do not assume empty permission overwrites.")


def _unconfirmed_thread_write(
    receipt: dict[str, str], exc: Exception | None = None, permission: str = "",
) -> str:
    if receipt:
        message = "Thread created, but its first message was not confirmed. Check the thread before retrying the message."
    else:
        message = "Discord did not confirm the new thread. Check the parent channel before retrying."
    extra = {}
    if isinstance(exc, DiscordAPIError):
        extra["http_status"] = exc.status
        if exc.status == 429:
            extra["retry_after"] = exc.retry_after
        if exc.status == 403 and permission:
            message += f" Check the bot's {permission} permission in the target channel."
    return tool_error(message, retry_safe=False, **receipt, **extra)


def _create_thread(args: dict[str, Any], token: str) -> str:
    channel_id = args.get("channel_id")
    if not _is_snowflake(channel_id):
        return tool_error("create_thread requires a Discord snowflake string for channel_id.")
    parent_type = args.get("type")
    if parent_type not in ("text", "announcement", "forum", "media"):
        return tool_error("create_thread requires the parent type: text, announcement, forum, or media. Use get_channel to check it.")
    forum_post = parent_type in ("forum", "media")
    name = args.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        return tool_error("create_thread requires a non-empty name of up to 100 characters.")
    content = args.get("content")
    if content is not None and (not isinstance(content, str) or not content.strip() or len(content) > 2000):
        return tool_error("create_thread content must be non-empty and at most 2000 characters.")
    embeds = validate_embeds(args["embeds"]) if "embeds" in args else []
    if forum_post and content is None and not embeds:
        return tool_error("Forum and media posts require first-message content or embeds.")
    if args.get("file_path") is not None or "file_paths" in args:
        return tool_error("create_thread accepts text and embeds, not file uploads. Use send_message to attach files to an existing thread.")
    message_id = args.get("message_id")
    if message_id is not None and (forum_post or not _is_snowflake(message_id)):
        return tool_error("message_id must be a Discord snowflake string and is only for text or announcement channels.")
    if parent_type == "announcement" and message_id is None:
        return tool_error("An announcement thread requires the ID of an existing message in the parent channel.")

    applied_tags = args.get("applied_tags")
    if applied_tags is not None and (
        not forum_post
        or not isinstance(applied_tags, list)
        or len(applied_tags) > 5
        or not all(_is_snowflake(tag_id) for tag_id in applied_tags)
        or len(set(applied_tags)) != len(applied_tags)
    ):
        return tool_error("applied_tags accepts up to five distinct Discord snowflake strings for forum and media posts.")

    path = f"/channels/{channel_id}/threads"
    body: dict[str, Any] = {"name": name}
    if args.get("auto_archive_duration") is not None:
        body["auto_archive_duration"] = args["auto_archive_duration"]
    if args.get("slowmode_seconds") is not None:
        body["rate_limit_per_user"] = args["slowmode_seconds"]
    if applied_tags:
        body["applied_tags"] = applied_tags
    first_message = None
    if content is not None or embeds:
        first_message = {"allowed_mentions": {"parse": []}}
        if content is not None:
            first_message["content"] = content
        if embeds:
            first_message["embeds"] = embeds
    if forum_post:
        body["message"] = first_message
    elif message_id is not None:
        path = f"/channels/{channel_id}/messages/{message_id}/threads"
    else:
        body["type"] = 11  # Discord otherwise defaults to a private thread.

    dry_run = args.get("dry_run", False)
    if dry_run is True:
        follow_up = {}
        if not forum_post and first_message is not None:
            follow_up["follow_up"] = {
                "method": "POST", "path": "/channels/{thread_id}/messages", "body": first_message,
            }
        return tool_result(dry_run=True, method="POST", path=path, body=body, **follow_up)
    if dry_run is not False:
        return tool_error("dry_run must be a boolean.")

    parent = _read_guild_channel(channel_id, token)
    if parent["type"] != _CHANNEL_TYPES[parent_type]:
        actual = _CHANNEL_TYPE_NAMES.get(parent["type"], "unsupported")
        return tool_error(f"The parent channel is {actual}, not {parent_type}.")
    if forum_post:
        if _requires_thread_tag(parent) and not applied_tags:
            return tool_error("The parent channel requires at least one tag. Use get_channel to read the available tags.")
        if applied_tags and not set(applied_tags).issubset(tag["id"] for tag in _available_thread_tags(parent)):
            return tool_error("An applied tag is not available in the parent channel. Check the tags with get_channel.")

    receipt: dict[str, str] = {}
    try:
        thread = _discord_request("POST", path, token, body)
        expected_type = 10 if parent_type == "announcement" else 11
        thread_id = thread.get("id") if isinstance(thread, dict) else None
        if (
            not isinstance(thread, dict)
            or not _is_snowflake(thread_id)
            or thread_id == channel_id
            or (message_id is not None and thread_id != message_id)
            or thread.get("parent_id") != channel_id
            or thread.get("guild_id") != parent["guild_id"]
            or thread.get("type") != expected_type
        ):
            return _unconfirmed_thread_write(receipt)
        receipt = {
            "channel_id": channel_id, "thread_id": thread_id,
            "thread_url": f"https://discord.com/channels/{parent['guild_id']}/{thread_id}",
        }
        if first_message is None:
            return tool_result(success=True, **receipt)
        message = (
            thread.get("message") if forum_post
            else _discord_request("POST", f"/channels/{thread_id}/messages", token, first_message)
        )
        if (
            not isinstance(message, dict)
            or not _is_snowflake(message.get("id"))
            or (forum_post and message["id"] != thread_id)
            or message.get("channel_id") != thread_id
        ):
            return _unconfirmed_thread_write(receipt)
        return tool_result(success=True, message_id=message["id"], **receipt)
    except (DiscordAPIError, OSError, HTTPException, ValueError) as exc:
        permission = "SEND_MESSAGES" if forum_post else (
            "SEND_MESSAGES_IN_THREADS" if receipt else "CREATE_PUBLIC_THREADS"
        )
        return _unconfirmed_thread_write(receipt, exc, permission)


def _validate_target_ids(args: dict[str, Any]) -> None:
    if args.get("action") == "get_message":
        for key in ("channel_id", "message_id"):
            if key not in args:
                raise InputValidationError(f"{key} is required for get_message.")
    for key in ("guild_id", "channel_id", "role_id", "user_id", "target_id",
                "webhook_id", "message_id", "reply_to_message_id", "category_id",
                "archive_category_id", "before", "after", "around"):
        if key in args and not (args[key] is None and (key == "category_id" or (key == "channel_id" and args.get("action") in ("create_scheduled_event", "update_scheduled_event")))) and not _is_snowflake(args[key]):
            raise InputValidationError(f"{key} must be a Discord snowflake string.")
    if "invite_code" in args and (
        not isinstance(args["invite_code"], str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", args["invite_code"])
    ):
        raise InputValidationError("invite_code must be a single Discord invite code.")


def _validate_common_fields(args: dict[str, Any]) -> None:
    if "permission_overwrites" in args:
        if args.get("action") not in ("create_channel", "create_category"):
            raise InputValidationError("permission_overwrites is only supported during channel or category creation.")
        _validated_overwrites(args["permission_overwrites"])
    for field in ("nsfw", "hoist", "mentionable", "temporary"):
        if field in args and args[field] is not None and type(args[field]) is not bool:
            raise InputValidationError(f"{field} must be a boolean.")
    for field, lower, upper in (
        ("limit", 1, 100), ("slowmode_seconds", 0, 21600),
        ("position", 0, None), ("user_limit", 0, 10000),
        ("bitrate", 8000, None), ("max_age", 0, 604800),
        ("max_uses", 0, 100), ("delete_message_seconds", 0, 604800),
    ):
        value = args.get(field)
        if value is not None and (
            type(value) is not int or value < lower or (upper is not None and value > upper)
        ):
            raise InputValidationError(f"{field} is outside the supported integer range.")
    if "name" in args and (
        not isinstance(args["name"], str) or not args["name"].strip() or len(args["name"]) > 100
    ):
        raise InputValidationError("name must be a non-empty string of up to 100 characters.")
    for field in ("topic", "nickname", "content", "file_path"):
        value = args.get(field)
        if value is not None and not isinstance(value, str):
            raise InputValidationError(f"{field} must be a string.")
    timeout = args.get("timeout_minutes")
    if timeout is not None and (
        type(timeout) not in (int, float) or not 0 <= timeout <= 40320
    ):
        raise InputValidationError("timeout_minutes must be between 0 and 40320 (28 days).")
    for field in ("default_auto_archive_duration", "auto_archive_duration"):
        duration = args.get(field)
        if duration is not None and (type(duration) is not int or duration not in (60, 1440, 4320, 10080)):
            raise InputValidationError(f"{field} must be 60, 1440, 4320 or 10080.")


def _validate_positions(positions: Any) -> None:
    seen = set()
    for entry in positions:
        if (not isinstance(entry, dict) or set(entry) != {"id", "position"}
                or not _is_snowflake(entry.get("id"))
                or type(entry.get("position")) is not int or entry["position"] < 0
                or entry["id"] in seen):
            raise InputValidationError("positions requires distinct snowflake IDs and non-negative integer positions.")
        seen.add(entry["id"])


def _message_summary(msg: Any, channel_id: str, expected_id: str | None = None) -> dict[str, Any]:
    """Project Discord message metadata without downloading or executing content."""
    if (not isinstance(msg, dict) or not _is_snowflake(msg.get("id"))
            or ("channel_id" in msg and msg["channel_id"] != channel_id)
            or (expected_id is not None
                and (msg["id"] != expected_id or msg.get("channel_id") != channel_id))):
        raise InputValidationError("Discord did not confirm the expected message identity.")
    author = msg.get("author") or {}
    attachments = msg.get("attachments")
    embeds = msg.get("embeds")
    reactions = msg.get("reactions")
    content = msg.get("content")
    # Missing fields are unknown, not evidence that a message has no media.
    attachment_items = None if not isinstance(attachments, list) else [
        {key: item[key] for key in ("id", "filename", "description", "content_type",
                                  "size", "width", "height", "url", "proxy_url", "flags")
         if key in item}
        for item in attachments if isinstance(item, dict)
    ]
    embed_items = None if not isinstance(embeds, list) else [
        {**{key: item[key] for key in ("type", "title", "description", "url") if key in item},
         **{key: {field: item[key][field] for field in ("url", "proxy_url", "width", "height")
                  if field in item[key]}
            for key in ("image", "thumbnail", "video") if isinstance(item.get(key), dict)}}
        for item in embeds if isinstance(item, dict)
    ]
    reaction_items = None if not isinstance(reactions, list) else [
        {**{key: item[key] for key in ("count", "count_details", "me", "me_burst") if key in item},
         "emoji": {key: item["emoji"][key] for key in ("id", "name", "animated")
                   if key in item["emoji"]} if isinstance(item.get("emoji"), dict) else None}
        for item in reactions if isinstance(item, dict)
    ]
    result = {
        "id": msg["id"], "channel_id": channel_id,
        "author": author.get("username"), "author_id": author.get("id"),
        "content": content, "timestamp": msg.get("timestamp"),
        "edited_timestamp": msg.get("edited_timestamp"),
        "attachments": attachment_items, "embeds": embed_items, "reactions": reaction_items,
        "type": msg.get("type"),
    }
    if not content and not attachment_items and not embed_items:
        result["content_visibility"] = "unknown_or_empty"
    return result


def _message_receipt(msg: Any, channel_id: str, expected_id: str | None = None) -> str:
    if (
        not isinstance(msg, dict)
        or not _is_snowflake(msg.get("id"))
        or ("channel_id" in msg and msg["channel_id"] != channel_id)
        or (expected_id is not None and msg["id"] != expected_id)
    ):
        return tool_error("Discord did not confirm the expected message. Read the channel before retrying.",
                          retry_safe=False)
    return tool_result(success=True, message_id=msg["id"], channel_id=channel_id)


def _scoped_handler(handler, schema, args: Dict[str, Any], *, native_approval=False, **kwargs: Any) -> str:
    if not isinstance(args, dict):
        return handler(args, **kwargs)
    action = str(args.get("action") or "").strip()
    if action not in schema["parameters"]["properties"]["action"]["enum"] or action not in SCOPED_ACTIONS:
        return tool_error(f"Unknown {schema['name']} action: {action}")
    try:
        _validate_target_ids(args)
        _validate_common_fields(args)
        if "dry_run" in args and type(args["dry_run"]) is not bool:
            raise InputValidationError("dry_run must be a boolean.")
        credential = _get_bot_token()
        if not credential:
            return handler(args, **kwargs)
        policy = Scope(_load_config())
        _authorize_creation_overwrites(policy, args)
        verified = policy.authorize(action, args,
            lambda method, path: _discord_request(method, path, credential))
    except (ScopeError, InputValidationError) as exc:
        return tool_error(str(exc))
    except DiscordAPIError as exc:
        return _public_api_error(action, exc)
    except Exception:
        return tool_error("Could not verify administrative scope; request denied.")
    approved_action = None
    deletion_snapshot = None
    if native_approval and args.get("dry_run") is not True:
        try:
            # Work on a private JSON copy so the exact approved payload is executed.
            args = json.loads(json.dumps(args, allow_nan=False))
            sensitive = action in _DESTRUCTIVE_ACTIONS and not _destructive_allowed(action)
            evidence = None
            role_check = None
            steps = None
            if action in ("create_channel", "create_category") and "permission_overwrites" in args:
                evidence = 0
                for overwrite in _validated_overwrites(args["permission_overwrites"]):
                    evidence |= int(overwrite["allow"])
                sensitive = elevated(evidence)
            elif action in ("create_role", "update_role"):
                bits = _resolve_permissions(args.get("permissions"), args.get("raw_permissions"))
                if bits is not None:
                    evidence = int(bits)
                    sensitive = elevated(evidence)
            elif action == "set_channel_permission":
                bits = _resolve_permissions(args.get("allow"), args.get("raw_allow"))
                if bits is not None:
                    evidence = int(bits)
                    sensitive = elevated(evidence)
            elif action == "assign_role":
                role_check = lambda: role_evidence(args.get("guild_id"), args.get("role_id"),
                    lambda method, route: _discord_request(method, route, credential))
                evidence = role_check()
                sensitive = elevated(evidence)
            elif action == "apply_server_structure":
                from .structure import definition
                desired = definition(args.get("desired_structure"), args.get("guild_id"))
                potential = any(elevated(int(row.get("permissions", "0"))) for row in desired["roles"]) or any(
                    "id" in row and ("parent_id" in row or "parent_key" in row) for row in desired["channels"])
                # An exported definition can contain unchanged elevated roles and parents.
                # Check the live diff only when those fields might need approval.
                if potential:
                    preview = json.loads(handler({**args, "dry_run": True}))
                    if preview.get("dry_run") is not True:
                        return tool_result(**preview)
                    planned = manage_structure("plan_server_structure", args,
                        lambda method, route: _discord_request(method, route, credential),
                        lambda operation: policy.actions is None or operation in policy.actions)
                    if planned.get("plan_id") != args.get("plan_id"):
                        return tool_error("Plan is stale or definition changed; generate a new plan.")
                    steps = planned["steps"]
                    if policy.actions is not None and any(step["action"] not in policy.actions for step in steps):
                        return tool_error("Administrative scope denies a constituent operation.")
                    sensitive = any(
                        (step["kind"] == "roles" and elevated(int(step["body"].get("permissions", "0"))))
                        or (step["action"] == "update_channel" and
                            ("parent_id" in step["body"] or "parent_key" in step["body"]))
                        for step in steps)
            if sensitive:
                # Prepare the actual handler's offline preview first: malformed
                # operations must not generate approval cards.
                preview = json.loads(handler({**args, "dry_run": True}))
                if preview.get("dry_run") is not True:
                    return tool_result(**preview)
                # A failed target read is not a consent decision. Do not
                # prompt for a channel that Discord cannot confirm.
                target = None
                if action == "delete_channel":
                    try:
                        target = _read_guild_channel(args["channel_id"], credential)
                    except DiscordAPIError as exc:
                        if exc.status not in (403, 404):
                            raise
                        error = json.loads(_public_api_error(action, exc))
                        error.update(error="Discord could not locate or authorize access to the target channel. No approval was requested and no deletion was sent.",
                                     approval_outcome="not_requested", executed=False, retry_safe=False)
                        return tool_result(**error)
                    if args.get("guild_id") is not None and args["guild_id"] != target["guild_id"]:
                        return tool_error("Target channel belongs to a different guild. No deletion was sent.")
                    deletion_snapshot = _recreate_args(target)
                def display_request(method, route):
                    if target is not None and method == "GET" and route == f"/channels/{args['channel_id']}":
                        return target
                    return _discord_request(method, route, credential)
                decision = request_native_approval(schema["name"], args,
                    lambda interactive: approval_description(action, args, evidence, steps=steps,
                        request=display_request if interactive else None),
                    evidence)
                if decision.approved is not True:
                    return tool_result(**approval_error(decision))
                # Re-check current operator scope after the potentially long human wait.
                if _get_bot_token() != credential:
                    return tool_error("Bot credentials changed during approval. Request a new approval.")
                current_policy = Scope(_load_config())
                _authorize_creation_overwrites(current_policy, args)
                current_policy.authorize(action, args,
                    lambda method, path: _discord_request(method, path, credential))
                if role_check is not None and role_check() != evidence:
                    return tool_error("Role permissions changed during approval. Inspect and request a new approval.")
                approved_action = action
        except (ScopeError, InputValidationError, AdminError) as exc:
            return tool_error(str(exc))
        except DiscordAPIError as exc:
            return _public_api_error(action, exc)
        except Exception:
            return tool_error("Could not verify native approval. Request denied.")
    response = handler(args, approved_action=approved_action, **kwargs)
    if approved_action == "delete_channel":
        result = json.loads(response)
        if result.get("success") is True:
            result["recreate_args"] = deletion_snapshot
            result["recreate_note"] = "Point-in-time pre-deletion structure only; no message history, integrations, or unsupported settings."
            return tool_result(**result)
    if not verified and args.get("dry_run") is True and action not in READ_ACTIONS:
        data = json.loads(response)
        if data.get("dry_run") is True:
            data["scope_verified"] = False
            data["scope_note"] = "Resource ownership must be verified at execution."
            return json.dumps(data)
    return response


def _channels_handler(args: Dict[str, Any], **kwargs: Any) -> str:
    return _scoped_handler(_channels_impl, _CHANNELS_SCHEMA, args)


def _channels_impl(args: Dict[str, Any], *, approved_action=None, **_kw: Any) -> str:
    if not isinstance(args, dict):
        return tool_error("Arguments must be an object.")
    action = str(args.get("action") or "").strip()
    token = _get_bot_token()
    if not token:
        return tool_error("DISCORD_BOT_TOKEN not set.")

    try:
        _validate_target_ids(args)
        _validate_common_fields(args)
        if "dry_run" in args and type(args["dry_run"]) is not bool:
            raise InputValidationError("dry_run must be a boolean.")
    except ValueError as exc:
        return tool_error(str(exc))

    try:
        if action in MOD_CHANNEL_ACTIONS:
            reason = args.get("reason")
            if reason is not None and (action != "bulk_delete_messages" or not isinstance(reason, str) or not reason.strip() or len(reason) > 512):
                return tool_error("reason is only supported for bulk deletion and must be 1 to 512 characters.")

            def moderation_request(verb, route, *body):
                try:
                    if verb == "GET" or reason is None:
                        return _discord_request(verb, route, token, *body)
                    return _discord_request(verb, route, token, *body, reason=reason)
                except DiscordAPIError as exc:
                    if verb != "GET" and exc.status >= 500:
                        raise AdminWriteUnconfirmed(exc.status) from exc
                    raise
                except (OSError, HTTPException, json.JSONDecodeError, UnicodeError) as exc:
                    if verb != "GET":
                        raise AdminWriteUnconfirmed() from exc
                    raise
            try:
                data = manage_moderation(action, args, moderation_request, lambda: approved_action == action or _destructive_allowed(action))
                if data.get("dry_run") and reason is not None:
                    data["headers"] = {"X-Audit-Log-Reason": urllib.parse.quote(reason, safe="")}
                return tool_result(**data)
            except AdminWriteUnconfirmed as exc:
                data = admin_uncertain()
                if exc.status is not None:
                    data["http_status"] = exc.status
                return tool_result(**data)
            except AdminError as exc:
                return tool_error(str(exc))

        if action == "get_channel":
            return _get_channel(args, token)

        if action == "create_thread":
            return _create_thread(args, token)

        if action in FORUM_ACTIONS:
            def forum_request(verb, route, *body):
                try:
                    return _discord_request(verb, route, token, *body)
                except DiscordAPIError as exc:
                    if verb == "PATCH" and exc.status >= 500:
                        raise ForumWriteUnconfirmed(exc.status) from exc
                    raise
                except (OSError, HTTPException, ValueError) as exc:
                    if verb == "PATCH":
                        raise ForumWriteUnconfirmed() from exc
                    raise

            try:
                with _rate_limits.lock:
                    return tool_result(**manage_forum(action, args, forum_request))
            except ForumWriteUnconfirmed as exc:
                details = {"http_status": exc.status} if exc.status is not None else {}
                return tool_error("Discord did not confirm the requested forum change. Inspect current state before retrying.",
                                  retry_safe=False, **details)
            except ForumError as exc:
                return tool_error(str(exc))

        if action in THREAD_ACTIONS:
            try:
                return tool_result(**manage_thread(action, args,
                    lambda verb, route, *body: _discord_request(verb, route, token, *body)))
            except ThreadError as exc:
                return tool_error(str(exc))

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
            if "permission_overwrites" in args:
                body["permission_overwrites"] = _validated_overwrites(args["permission_overwrites"])
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/guilds/{args['guild_id']}/channels", body=body)
            if "permission_overwrites" in body:
                return _create_with_overwrites(args, body, token, "category")
            ch = _discord_request("POST", f"/guilds/{args['guild_id']}/channels", token, body)
            return tool_result(success=True, category=_channel_summary(ch))

        if action == "create_channel":
            ch_type = _CHANNEL_TYPES.get(str(args.get("type", "text")).lower())
            if ch_type is None:
                return tool_error(f"Unknown channel type {args.get('type')!r}. Valid: {list(_CHANNEL_TYPES)}")
            if ch_type == 2 and (args.get("user_limit") or 0) > 99:
                return tool_error("user_limit exceeds 99 for a voice channel.")
            body: Dict[str, Any] = {"name": args["name"], "type": ch_type}
            for key, src in (
                ("parent_id", "category_id"), ("topic", "topic"), ("position", "position"),
                ("nsfw", "nsfw"), ("rate_limit_per_user", "slowmode_seconds"),
                ("bitrate", "bitrate"), ("user_limit", "user_limit"),
                ("default_auto_archive_duration", "default_auto_archive_duration"),
            ):
                if args.get(src) is not None:
                    body[key] = args[src]
            if "permission_overwrites" in args:
                body["permission_overwrites"] = _validated_overwrites(args["permission_overwrites"])
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="POST", path=f"/guilds/{args['guild_id']}/channels", body=body)
            if "permission_overwrites" in body:
                return _create_with_overwrites(args, body, token, "channel")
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
            _validate_positions(positions)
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
            if not isinstance(prefix, str) or not prefix or len(prefix) >= 100:
                return tool_error("prefix must be a non-empty string shorter than 100 characters.")
            if args.get("dry_run"):
                body = {}
                if args.get("archive_category_id"):
                    body["parent_id"] = args["archive_category_id"]
                return tool_result(
                    dry_run=True, method="PATCH", path=f"/channels/{args['channel_id']}",
                    body=body, name_prefix=prefix, requires_current_name=True,
                    note="The existing channel name must be read before the final name can be determined.",
                )
            current = _discord_request("GET", f"/channels/{args['channel_id']}", token)
            new_name = current["name"] if current["name"].startswith(prefix) else f"{prefix}{current['name']}"
            if len(new_name) > 100:
                return tool_error("The archived channel name exceeds 100 characters.")
            body = {"name": new_name}
            if args.get("archive_category_id"):
                body["parent_id"] = args["archive_category_id"]
            ch = _discord_request("PATCH", f"/channels/{args['channel_id']}", token, body)
            return tool_result(success=True, archived=_channel_summary(ch))

        if action == "delete_channel":
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=f"/channels/{args['channel_id']}")
            if approved_action != action and not _destructive_allowed("delete_channel"):
                return tool_error(
                    "delete_channel requires explicit opt-in: add 'delete_channel' to "
                    "discord_server_admin.destructive_actions in config.yaml. "
                    "Consider archive_channel instead (non-destructive)."
                )
            _discord_request("DELETE", f"/channels/{args['channel_id']}", token)
            return tool_result(success=True, message=f"Channel {args['channel_id']} deleted.")

        if action == "set_channel_permission":
            target_type = str(args.get("target_type", "role")).lower()
            if target_type not in ("role", "member"):
                return tool_error("target_type must be role or member.")
            type_id = 0 if target_type == "role" else 1
            allow = _resolve_permissions(args.get("allow"), args.get("raw_allow"))
            deny = _resolve_permissions(args.get("deny"), args.get("raw_deny"))
            if int(allow or "0") & int(deny or "0"):
                return tool_error("Permission allow and deny cannot overlap.")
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

        if action == "send_message":
            content = args.get("content") or ""
            file_path = args.get("file_path")
            files = upload_paths(args)
            attachments = attachment_metadata(files)
            embeds = validate_embeds(args["embeds"], attachment_names={a["filename"] for a in attachments}) if "embeds" in args else []
            if not content.strip() and not files and not embeds:
                return tool_error("send_message needs 'content', 'file_path' or 'embeds'.")
            if len(content) > 2000:
                return tool_error(
                    f"content is {len(content)} chars, Discord's limit is 2000. "
                    "Split it into multiple send_message calls instead of truncating."
                )
            # Deny-by-default on mentions: nothing pings unless explicitly listed here,
            # so an agent can't accidentally @everyone/@here via message content.
            allowed_mentions: Dict[str, Any] = {"parse": []}
            mention_users = args.get("mention_user_ids", [])
            mention_roles = args.get("mention_role_ids", [])
            for field, ids in (("mention_user_ids", mention_users), ("mention_role_ids", mention_roles)):
                if not isinstance(ids, list) or len(ids) > 100 or not all(_is_snowflake(v) for v in ids):
                    return tool_error(f"{field} must be a list of at most 100 Discord snowflake strings.")
            if mention_users:
                allowed_mentions["users"] = list(dict.fromkeys(mention_users))
            if mention_roles:
                allowed_mentions["roles"] = list(dict.fromkeys(mention_roles))
            body: Dict[str, Any] = {"allowed_mentions": allowed_mentions}
            if content:
                body["content"] = content
            if embeds:
                body["embeds"] = embeds
            nonce = args.get("nonce")
            if nonce is not None:
                if not isinstance(nonce, str) or not nonce.strip() or len(nonce) > 25:
                    return tool_error("nonce must be a non-empty string of up to 25 characters.")
                body["nonce"] = nonce
                body["enforce_nonce"] = True
            if args.get("reply_to_message_id"):
                body["message_reference"] = {"message_id": args["reply_to_message_id"]}
                allowed_mentions["replied_user"] = False
            if args.get("dry_run"):
                preview = {"file_paths": files} if "file_paths" in args else {"file_path": file_path}
                if files:
                    body["attachments"] = attachments
                return tool_result(dry_run=True, method="POST", path=f"/channels/{args['channel_id']}/messages", body=body, **preview)
            try:
                if "file_paths" in args:
                    msg = _discord_upload_files("POST", f"/channels/{args['channel_id']}/messages", token, body, files)
                elif file_path:
                    msg = _discord_upload_file("POST", f"/channels/{args['channel_id']}/messages", token, body, file_path)
                else:
                    msg = _discord_request("POST", f"/channels/{args['channel_id']}/messages", token, body)
            except (FileNotFoundError, InputValidationError):
                raise
            except (OSError, HTTPException, json.JSONDecodeError, UnicodeError):
                return tool_error("Discord did not confirm message creation. Read the channel before retrying.",
                                  retry_safe=False)
            except DiscordAPIError as exc:
                if exc.status >= 500:
                    return tool_error("Discord did not confirm message creation. Read the channel before retrying.",
                                      retry_safe=False, http_status=exc.status)
                raise
            return _message_receipt(msg, args["channel_id"])

        if action == "edit_message":
            if args.get("file_path") is not None or "file_paths" in args:
                return tool_error("Attachment uploads are supported by send_message only.")
            content = args.get("content") or ""
            embeds = validate_embeds(args["embeds"]) if "embeds" in args else None
            if embeds is None and not content.strip():
                return tool_error("edit_message needs non-empty 'content' or explicit 'embeds'.")
            if len(content) > 2000:
                return tool_error(f"content is {len(content)} chars, Discord's limit is 2000.")
            body = {"allowed_mentions": {"parse": []}}
            if "content" in args and args["content"] is not None:
                body["content"] = content
            if embeds is not None:
                body["embeds"] = embeds
            path = f"/channels/{args['channel_id']}/messages/{args['message_id']}"
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="PATCH", path=path, body=body)
            try:
                msg = _discord_request("PATCH", path, token, body)
            except (OSError, HTTPException, json.JSONDecodeError, UnicodeError):
                return tool_error("Discord did not confirm message editing. Inspect the message before retrying.",
                                  retry_safe=False, message_id=args["message_id"], channel_id=args["channel_id"])
            except DiscordAPIError as exc:
                if exc.status >= 500:
                    return tool_error("Discord did not confirm message editing. Inspect the message before retrying.",
                                      retry_safe=False, http_status=exc.status,
                                      message_id=args["message_id"], channel_id=args["channel_id"])
                raise
            return _message_receipt(msg, args["channel_id"], args["message_id"])

        if action == "delete_message":
            path = f"/channels/{args['channel_id']}/messages/{args['message_id']}"
            if args.get("dry_run"):
                return tool_result(dry_run=True, method="DELETE", path=path)
            _discord_request("DELETE", path, token)
            return tool_result(success=True, message=f"Message {args['message_id']} deleted.")

        if action == "get_message":
            channel_id, message_id = args["channel_id"], args["message_id"]
            msg = _discord_request("GET", f"/channels/{channel_id}/messages/{message_id}", token)
            return tool_result(success=True, message=_message_summary(msg, channel_id, message_id))

        if action == "list_messages":
            limit = int(args.get("limit") or 20)
            cursors = {key: args[key] for key in ("before", "after", "around") if key in args}
            if len(cursors) > 1:
                return tool_error("before, after and around are mutually exclusive.")
            query = urllib.parse.urlencode({"limit": limit, **cursors})
            channel_id = args["channel_id"]
            msgs = _discord_request("GET", f"/channels/{channel_id}/messages?{query}", token)
            if not isinstance(msgs, list):
                return tool_error("Discord returned an invalid message history.")
            return tool_result(success=True, messages=[_message_summary(m, channel_id) for m in msgs])

        return tool_error(f"Unknown discord_channels action: {action}")

    except (EmbedError, AttachmentError) as exc:
        return tool_error(str(exc))
    except KeyError as exc:
        return tool_error(f"Missing required argument: {exc}")
    except DiscordAPIError as exc:
        if action in ("get_channel", "create_thread") and exc.status != 429:
            return tool_error("Could not read the Discord guild channel. Check the ID and VIEW_CHANNEL permission.",
                              http_status=exc.status)
        return _public_api_error(action, exc)
    except Exception as exc:
        if action in ("get_channel", "create_thread") and isinstance(exc, (OSError, HTTPException, ValueError)):
            return tool_error("Could not verify the Discord guild channel.")
        if isinstance(exc, InputValidationError):
            return tool_error(str(exc))
        return tool_error(f"discord_channels failed: {type(exc).__name__}.")


# ---------------------------------------------------------------------------
# discord_roles_members handlers
# ---------------------------------------------------------------------------


def _inspect_permissions(args: dict[str, Any], token: str) -> str:
    guild_id, channel_id = args.get("guild_id"), args.get("channel_id")
    if bool(guild_id) == bool(channel_id):
        return tool_error("Provide exactly one of guild_id or channel_id.")
    user_id, role_id = args.get("user_id"), args.get("role_id")
    if user_id and role_id:
        return tool_error("Provide at most one of user_id or role_id.")
    implicit = args.get("implicit", True)
    if "implicit" in args and (not channel_id or type(implicit) is not bool):
        return tool_error("implicit must be a boolean and is only supported for channel permissions.")
    current_bot = not user_id and not role_id
    if current_bot:
        identity = _discord_request("GET", "/users/@me", token)
        if not isinstance(identity, dict) or not _is_snowflake(identity.get("id")):
            return tool_error("Discord did not confirm the current bot identity.")
        user_id = identity["id"]
    subject_type = "role" if role_id else "member"
    subject_id = role_id or user_id
    scope = "channel" if channel_id else "guild"
    resource_id = channel_id or guild_id
    path = f"/{scope}s/{resource_id}/permissions/{subject_type}/{subject_id}"
    if channel_id and "implicit" in args:
        path += "?implicit=" + str(implicit).lower()
    response = _discord_request("GET", path, token)
    try:
        decoded = decode_permissions(response)
    except ValueError as exc:
        return tool_error(str(exc))
    result = {
        "success": True, "source": "discord_api", "scope": scope,
        "resource_id": resource_id, "subject_type": subject_type,
        "subject_id": subject_id, "current_bot": current_bot, **decoded,
    }
    if channel_id:
        result["implicit_requested"] = implicit
    result["limitations"] = (
        "Role results do not include other roles or member-specific restrictions. "
        "Permission bitfields do not guarantee a specific operation; Discord also enforces "
        "role hierarchy, thread access, timeouts and other contextual constraints."
    )
    if channel_id:
        result["limitations"] += " Discord does not apply implicit masking to bot members."
    return tool_result(**result)


_AUDITED_ROLE_ACTIONS = frozenset({
    "create_role", "update_role", "delete_role", "reorder_roles",
    "assign_role", "remove_role", "update_member", "kick_member", "ban_member",
}) | (AUTOMOD_ACTIONS - AUTOMOD_READ) | (EVENT_ACTIONS - EVENT_READ) | {"unban_member"}


def _roles_members_handler(args: Dict[str, Any], **kwargs: Any) -> str:
    return _scoped_handler(_roles_members_impl, _ROLES_MEMBERS_SCHEMA, args)


def _roles_members_impl(args: Dict[str, Any], *, approved_action=None, **_kw: Any) -> str:
    if not isinstance(args, dict):
        return tool_error("Arguments must be an object.")
    action = str(args.get("action") or "").strip()
    token = _get_bot_token()
    if not token:
        return tool_error("DISCORD_BOT_TOKEN not set.")

    try:
        _validate_target_ids(args)
        _validate_common_fields(args)
        if "dry_run" in args and type(args["dry_run"]) is not bool:
            raise InputValidationError("dry_run must be a boolean.")
    except ValueError as exc:
        return tool_error(str(exc))

    reason = args.get("reason")
    if reason is not None:
        if action not in _AUDITED_ROLE_ACTIONS:
            return tool_error("reason is not supported for this action.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 512:
            return tool_error("reason must be a non-empty string of up to 512 characters.")

    def request(method: str, path: str, token: str, *body: Any) -> Any:
        if method != "GET" and action in PREFLIGHT_ACTIONS:
            enabled = _load_config().get("hierarchy_preflight", False)
            if type(enabled) is not bool:
                raise InputValidationError("hierarchy_preflight must be a boolean.")
            if enabled:
                hierarchy = Hierarchy(args["guild_id"],
                    lambda verb, route: _discord_request(verb, route, token))
                def nonmember(exc):
                    if not isinstance(exc, DiscordAPIError) or exc.status != 404:
                        return False
                    try:
                        payload = json.loads(exc.body)
                    except (ValueError, TypeError):
                        return False
                    return isinstance(payload, dict) and payload.get("code") == 10007
                hierarchy.check(action, args, body[0] if body else None, nonmember_ban=nonmember)
        if reason is None:
            return _discord_request(method, path, token, *body)
        return _discord_request(method, path, token, *body, reason=reason)

    def result(**kwargs: Any) -> str:
        if kwargs.get("dry_run") and reason is not None:
            kwargs["headers"] = {"X-Audit-Log-Reason": urllib.parse.quote(reason, safe="")}
        return tool_result(**kwargs)

    def admin_request(verb, route, *body):
        try:
            if verb == "GET":
                return _discord_request(verb, route, token)
            return request(verb, route, token, *body)
        except DiscordAPIError as exc:
            if verb != "GET" and exc.status >= 500:
                raise AdminWriteUnconfirmed(exc.status) from exc
            raise
        except (OSError, HTTPException, json.JSONDecodeError, UnicodeError) as exc:
            if verb != "GET":
                raise AdminWriteUnconfirmed() from exc
            raise

    try:
        if action in {"list_guilds", "get_guild"}:
            try:
                policy = Scope(_load_config())
                read = lambda verb, route: _discord_request(verb, route, token)
                policy.authorize(action, args, read)
                if action == "list_guilds":
                    return tool_result(**list_guilds(args, read, policy.guilds))
                return tool_result(**get_guild(args, read))
            except (GuildError, ScopeError) as exc:
                return tool_error(str(exc))

        if action in STRUCTURE_ACTIONS:
            try:
                policy = Scope(_load_config())
                with _rate_limits.lock:
                    return tool_result(**manage_structure(action, args, admin_request,
                        lambda operation: policy.actions is None or operation in policy.actions))
            except (AdminError, HierarchyError, ScopeError) as exc:
                return tool_error(str(exc))

        if action in REPORT_ACTIONS:
            try:
                return tool_result(**report_server(action, args,
                    lambda verb, route: _discord_request(verb, route, token),
                    lambda exc: isinstance(exc, DiscordAPIError) and exc.status in (403, 404)))
            except AdminError as exc:
                return tool_error(str(exc))

        if action in AUTOMOD_ACTIONS | EVENT_ACTIONS | BAN_ACTIONS:
            try:
                handler = manage_automod if action in AUTOMOD_ACTIONS else manage_event if action in EVENT_ACTIONS else manage_bans
                return result(**handler(action, args, admin_request))
            except AdminWriteUnconfirmed as exc:
                data = admin_uncertain()
                if exc.status is not None:
                    data["http_status"] = exc.status
                return tool_result(**data)
            except AdminError as exc:
                return tool_error(str(exc))

        if action == "inspect_permissions":
            return _inspect_permissions(args, token)

        if action == "inspect_capabilities":
            return tool_result(**discover(args,
                lambda verb, route: _discord_request(verb, route, token),
                lambda exc: isinstance(exc, DiscordAPIError) and exc.status in (403, 404)))

        if action == "inspect_hierarchy":
            guild_id = args.get("guild_id")
            if not _is_snowflake(guild_id):
                return tool_error("inspect_hierarchy requires guild_id.")
            hierarchy = Hierarchy(guild_id, lambda verb, route: _discord_request(verb, route, token))
            return tool_result(success=True, **hierarchy.inspect(args.get("role_id"), args.get("user_id")))

        if action == "list_roles":
            roles = request("GET", f"/guilds/{args['guild_id']}/roles", token)
            return result(success=True, roles=[_role_summary(r) for r in roles])

        if action == "reorder_roles":
            positions = args.get("positions")
            if not isinstance(positions, list) or not positions:
                return tool_error("reorder_roles needs 'positions': [{id, position}, ...]")
            _validate_positions(positions)
            if args.get("dry_run"):
                return result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/roles", body=positions)
            request("PATCH", f"/guilds/{args['guild_id']}/roles", token, positions)
            return result(success=True, message=f"Reordered {len(positions)} role(s).")

        if action == "create_invite":
            body = {}
            for key in ("max_age", "max_uses"):
                if args.get(key) is not None:
                    body[key] = args[key]
            if args.get("temporary") is not None:
                body["temporary"] = bool(args["temporary"])
            if args.get("dry_run"):
                return result(dry_run=True, method="POST", path=f"/channels/{args['channel_id']}/invites", body=body)
            inv = request("POST", f"/channels/{args['channel_id']}/invites", token, body)
            return result(success=True, invite={"code": inv.get("code"), "url": f"https://discord.gg/{inv.get('code')}"})

        if action == "list_invites":
            invites = request("GET", f"/guilds/{args['guild_id']}/invites", token)
            return result(success=True, invites=[
                {"code": i.get("code"), "channel_id": (i.get("channel") or {}).get("id"), "uses": i.get("uses"), "max_uses": i.get("max_uses")}
                for i in invites
            ])

        if action == "revoke_invite":
            if args.get("dry_run"):
                return result(dry_run=True, method="DELETE", path=f"/invites/{args['invite_code']}")
            request("DELETE", f"/invites/{args['invite_code']}", token)
            return result(success=True, message=f"Invite {args['invite_code']} revoked.")

        if action == "list_audit_log":
            params = ""
            limit = args.get("limit")
            if limit:
                params = f"?limit={min(int(limit), 100)}"
            entries = request("GET", f"/guilds/{args['guild_id']}/audit-logs{params}", token)
            return result(success=True, audit_log=entries.get("audit_log_entries", []) if isinstance(entries, dict) else entries)

        if action == "member_info":
            member = request("GET", f"/guilds/{args['guild_id']}/members/{args['user_id']}", token)
            return result(success=True, member={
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
                return result(dry_run=True, method="POST", path=f"/guilds/{args['guild_id']}/roles", body=body)
            role = request("POST", f"/guilds/{args['guild_id']}/roles", token, body)
            return result(success=True, role=_role_summary(role))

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
                return result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/roles/{args['role_id']}", body=body)
            role = request("PATCH", f"/guilds/{args['guild_id']}/roles/{args['role_id']}", token, body)
            return result(success=True, role=_role_summary(role))

        if action == "delete_role":
            if args.get("dry_run"):
                return result(dry_run=True, method="DELETE", path=f"/guilds/{args['guild_id']}/roles/{args['role_id']}")
            if approved_action != action and not _destructive_allowed("delete_role"):
                return tool_error(
                    "delete_role requires explicit opt-in: add 'delete_role' to "
                    "discord_server_admin.destructive_actions in config.yaml."
                )
            request("DELETE", f"/guilds/{args['guild_id']}/roles/{args['role_id']}", token)
            return result(success=True, message=f"Role {args['role_id']} deleted.")

        if action == "assign_role":
            if args.get("dry_run"):
                return result(dry_run=True, method="PUT", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}")
            request("PUT", f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}", token)
            return result(success=True, message=f"Role {args['role_id']} assigned to {args['user_id']}.")

        if action == "remove_role":
            if args.get("dry_run"):
                return result(dry_run=True, method="DELETE", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}")
            request("DELETE", f"/guilds/{args['guild_id']}/members/{args['user_id']}/roles/{args['role_id']}", token)
            return result(success=True, message=f"Role {args['role_id']} removed from {args['user_id']}.")

        if action == "update_member":
            body = {}
            if "nickname" in args:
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
                return result(dry_run=True, method="PATCH", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}", body=body)
            request("PATCH", f"/guilds/{args['guild_id']}/members/{args['user_id']}", token, body)
            return result(success=True, message=f"Member {args['user_id']} updated.")

        if action == "kick_member":
            if args.get("dry_run"):
                return result(dry_run=True, method="DELETE", path=f"/guilds/{args['guild_id']}/members/{args['user_id']}")
            if approved_action != action and not _destructive_allowed("kick_member"):
                return tool_error(
                    "kick_member requires explicit opt-in: add 'kick_member' to "
                    "discord_server_admin.destructive_actions in config.yaml."
                )
            request("DELETE", f"/guilds/{args['guild_id']}/members/{args['user_id']}", token)
            return result(success=True, message=f"Member {args['user_id']} kicked.")

        if action == "ban_member":
            body = {}
            if args.get("delete_message_seconds") is not None:
                body["delete_message_seconds"] = min(int(args["delete_message_seconds"]), 604800)
            if args.get("dry_run"):
                return result(dry_run=True, method="PUT", path=f"/guilds/{args['guild_id']}/bans/{args['user_id']}", body=body)
            if approved_action != action and not _destructive_allowed("ban_member"):
                return tool_error(
                    "ban_member requires explicit opt-in: add 'ban_member' to "
                    "discord_server_admin.destructive_actions in config.yaml."
                )
            request("PUT", f"/guilds/{args['guild_id']}/bans/{args['user_id']}", token, body or None)
            return result(success=True, message=f"Member {args['user_id']} banned.")

        return tool_error(f"Unknown discord_roles_members action: {action}")

    except HierarchyBlocked as exc:
        return tool_error(str(exc), hierarchy_blocked=True)
    except (HierarchyError, CapabilityError) as exc:
        return tool_error(str(exc))
    except KeyError as exc:
        return tool_error(f"Missing required argument: {exc}")
    except DiscordAPIError as exc:
        if exc.status == 404 and action == "member_info":
            try:
                payload = json.loads(exc.body)
            except (ValueError, TypeError):
                payload = {}
            if isinstance(payload, dict) and payload.get("code") == 10007:
                return tool_error(
                    "Unknown Member: this user is not a member of the specified guild, or the user/guild ID is incorrect. Verify the guild and actual user ID from trusted context; do not retry the unchanged lookup.",
                    discord_code=10007, http_status=404, retryable=False,
                )
        return _public_api_error(action, exc)
    except Exception as exc:
        if isinstance(exc, InputValidationError):
            return tool_error(str(exc))
        return tool_error(f"discord_roles_members failed: {type(exc).__name__}.")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

_CHANNELS_SCHEMA = {
    "name": "discord_channels",
    "description": (
        "Manage Discord channels, categories, threads, messages, permission overwrites (RBAC), webhooks, and "
        "channel ordering. Actions: list_channels(guild_id), list_categories(guild_id), "
        "get_channel(channel_id) [read type, guild ID, parent, available tags, and recreate_args with explicit permission overwrites when available], "
        "create_category(guild_id, name, permission_overwrites?), create_channel(guild_id, name, type, permission_overwrites?) "
        "[for recreation, reuse verified recreate_args in the same guild; never infer missing overwrites as empty], "
        "update_channel(channel_id, ...) [name/topic/category_id/position/nsfw/"
        "slowmode_seconds/bitrate/user_limit/default_auto_archive_duration], "
        "archive_channel(channel_id) [non-destructive: renames + optionally moves, does not "
        "delete], delete_channel(channel_id) [requires native approval or config opt-in], "
        "reorder_channels(guild_id, positions:[{id,position}]), "
        "set_channel_permission(channel_id, target_id, target_type, allow, deny), "
        "remove_channel_permission(channel_id, target_id), list_channel_permissions(channel_id), "
        "create_webhook(channel_id, name), list_webhooks(channel_id), delete_webhook(webhook_id), "
        "list_forum_tags(channel_id), create_forum_tag(channel_id, tag_name, moderated?, emoji_id?, emoji_name?), "
        "update_forum_tag(channel_id, tag_id, tag_name?, moderated?, emoji_id?, emoji_name?), delete_forum_tag(channel_id, tag_id), "
        "update_forum(channel_id, requires_tag?, default_sort_order?, default_forum_layout?, default_reaction_emoji?, default_thread_rate_limit_per_user?), "
        "set_post_tags(channel_id, applied_tags) [replace tags on an existing forum/media post; use its thread ID], "
        "list_active_threads(guild_id), list_archived_threads(channel_id, archive_mode?, archive_before? or before?, limit?), "
        "update_thread(channel_id, name?, archived?, locked?, invitable?, auto_archive_duration?, slowmode_seconds?), "
        "list_thread_members(channel_id, after?, limit?), join_thread(channel_id), leave_thread(channel_id), "
        "add_thread_member(channel_id, user_id), remove_thread_member(channel_id, user_id), "
        "create_thread(channel_id, name, type, content?, embeds?, message_id?, applied_tags?, auto_archive_duration?, slowmode_seconds?) "
        "[creates a public thread or a forum/media post; use get_channel to verify the parent type first. "
        "Forum/media posts require content or embeds and may require tags. Announcement threads require "
        "an existing message_id. Starter text never pings. If the result includes retry_safe:false, "
        "verify the channel or returned thread before retrying], "
        "send_message(channel_id, content?, embeds?, file_path? or file_paths?, mention_user_ids?, mention_role_ids?, "
        "reply_to_message_id?, nonce?) [posts as this bot; content, embeds or local attachments (file_path or file_paths; "
        "image/file to attach, e.g. a chart you just generated) — at least one required; to tag "
        "someone, put <@user_id> or <@&role_id> in content AND list that id in "
        "mention_user_ids/mention_role_ids — nothing pings unless explicitly allow-listed here, "
        "so plain content can never trigger @everyone/@here], "
        "edit_message(channel_id, message_id, content?, embeds?) [edits this bot's own prior message; omit embeds to preserve, pass [] to remove], "
        "delete_message(channel_id, message_id), bulk_delete_messages(channel_id, message_ids, reason?) [2-100 recent IDs; requires native approval or config opt-in], "
        "add_reaction(channel_id, message_id, emoji), remove_own_reaction(channel_id, message_id, emoji), "
        "remove_user_reaction(channel_id, message_id, emoji, user_id), list_reaction_users(channel_id, message_id, emoji, limit?, after?, reaction_type?). "
        "list_messages(channel_id, limit?, before?, after?, around?) [read channel history with author IDs, attachments, embeds and reactions]. "
        "get_message(channel_id, message_id) [read one exact message with the same metadata; refresh expiring attachment URLs]. "
        "Use native vision_analyze on a relevant image URL when visual identity matters. Empty or unavailable content may reflect MESSAGE_CONTENT restrictions; never guess a reaction target or search for bot credentials. "
        "Server structure: export_server_structure(guild_id), plan_server_structure(guild_id, desired_structure), apply_server_structure(guild_id, desired_structure, plan_id) [apply reviewed plan; no deletion]. "
        "For member_info use the actual guild and user snowflake IDs; do not guess or retry Unknown Member unchanged. "
        "Sensitive registered tool calls use the native Hermes approval gate unless a destructive action is explicitly preauthorized. Every mutating action accepts dry_run:true to preview without executing. Operator scope may deny actions or resources; a preview is not authorization. For new or redesigned embeds, announcements or rich posts, load discord-server-admin:administering-discord and its embed-design reference before composing. Prefer concise mobile-first copy, inline facts, labeled links and a useful main image. Load the skill also for complex administration or uncertain writes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "list_channels", "list_categories", "list_channel_permissions", "get_channel",
                    "create_category", "create_channel", "update_channel",
                    "archive_channel", "delete_channel", "reorder_channels",
                    "set_channel_permission", "remove_channel_permission",
                    "create_webhook", "list_webhooks", "delete_webhook",
                    "create_thread", "send_message", "edit_message", "delete_message", "list_messages", "get_message",
                    "list_active_threads", "list_archived_threads", "update_thread", "list_thread_members",
                    "join_thread", "leave_thread", "add_thread_member", "remove_thread_member",
                    "list_forum_tags", "create_forum_tag", "update_forum_tag", "delete_forum_tag", "update_forum", "set_post_tags",
                    *sorted(MOD_CHANNEL_ACTIONS),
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
            "auto_archive_duration": {"type": "integer", "enum": [60, 1440, 4320, 10080], "description": "create_thread: inactivity minutes before auto-archive"},
            "tag_id": {"type": "string"},
            "tag_name": {"type": "string", "maxLength": 20},
            "moderated": {"type": "boolean"},
            "emoji_id": {"type": ["string", "null"]},
            "emoji_name": {"type": ["string", "null"]},
            "requires_tag": {"type": "boolean"},
            "default_sort_order": {"type": ["integer", "null"], "enum": [0, 1, None]},
            "default_forum_layout": {"type": "integer", "enum": [0, 1, 2]},
            "default_thread_rate_limit_per_user": {"type": "integer", "minimum": 0, "maximum": 21600},
            "default_reaction_emoji": {"type": ["object", "null"], "properties": {"emoji_id": {"type": ["string", "null"]}, "emoji_name": {"type": ["string", "null"]}}, "additionalProperties": False},
            "archive_mode": {"type": "string", "enum": ["public", "private", "joined_private"]},
            "archive_before": {"type": "string", "description": "ISO 8601 timestamp with timezone for public/private archives"},
            "archived": {"type": "boolean", "description": "update_thread: false reopens a thread"},
            "locked": {"type": "boolean"},
            "invitable": {"type": "boolean", "description": "Private thread member invitation setting"},
            "user_id": {"type": "string", "description": "Thread membership target"},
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
            "permission_overwrites": {"type": "array", "maxItems": 100,
                "description": "Explicit creation-time permission overwrites. Omit for normal creation; use verified recreate_args to preserve visibility.",
                "items": {"type": "object", "properties": {"id": {"type": "string"},
                    "type": {"type": "integer", "enum": [0, 1]}, "allow": {"type": "string"},
                    "deny": {"type": "string"}}, "required": ["id", "type", "allow", "deny"], "additionalProperties": False}},
            "webhook_id": {"type": "string"},
            "content": {"type": "string", "description": "Text for send_message, edit_message, or create_thread (max 2000 chars)"},
            "message_ids": {"type": "array", "minItems": 2, "maxItems": 100, "items": {"type": "string"}},
            "emoji": {"type": "string", "description": "Unicode emoji or custom name:id"},
            "reaction_type": {"type": "integer", "enum": [0, 1]},
            "reason": {"type": "string", "maxLength": 512, "description": "Bulk deletion audit reason"},
            "embeds": embed_schema(),
            "file_paths": {"type": "array", "minItems": 1, "maxItems": 10, "items": {"type": "string"}, "description": "send_message: local file paths; 8 MiB each and 20 MiB combined; use instead of file_path"},
            "file_path": {"type": "string", "description": "send_message: local filesystem path to a file/image to attach (max 8MB)"},
            "message_id": {"type": "string", "description": "For get_message/edit_message/delete_message or starting a thread from an existing message"},
            "applied_tags": {
                "type": "array", "items": {"type": "string"}, "maxItems": 5,
                "description": "create_thread: tag IDs from the parent forum or media channel",
            },
            "mention_user_ids": {"type": "array", "items": {"type": "string"}, "description": "User IDs allowed to be pinged by this send_message call"},
            "mention_role_ids": {"type": "array", "items": {"type": "string"}, "description": "Role IDs allowed to be pinged by this send_message call"},
            "reply_to_message_id": {"type": "string"},
            "nonce": {"type": "string", "maxLength": 25, "description": "send_message: unique operation ID; reuse only to retry the same message"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "list_messages: how many recent messages to fetch, default 20"},
            "before": {"type": "string", "description": "list_messages: retrieve messages before this message ID"},
            "after": {"type": "string", "description": "list_messages: retrieve messages after this message ID"},
            "around": {"type": "string", "description": "list_messages: retrieve messages around this message ID"},
            "dry_run": {"type": "boolean"},
        },
        "required": ["action"],
    },
}

_ROLES_MEMBERS_SCHEMA = {
    "name": "discord_roles_members",
    "description": (
        "Manage Discord roles (name, color, permissions, hoist, mentionable, ordering), "
        "invites, audit logs, members, native AutoMod rules and scheduled events. "
        "Actions: list_guilds(after?) [discover the bot’s servers without an ID; follow next_after if incomplete], get_guild(guild_id) [server details and approximate counts], list_roles(guild_id), inspect_permissions(guild_id or channel_id, user_id or role_id?, implicit?) [read computed Discord permissions; omit subject to inspect the current bot], "
        "inspect_capabilities(guild_id or channel_id) [read bot permissions and application intent access; advisory only], "
        "inspect_hierarchy(guild_id, role_id?, user_id?) [read bot rank and role/member eligibility; does not grant permissions], "
        "create_role(guild_id, name, color, permissions), "
        "update_role(guild_id, role_id, ...), delete_role(guild_id, role_id) [requires native approval or config "
        "opt-in], reorder_roles(guild_id, positions:[{id,position}]), "
        "assign_role(guild_id, user_id, role_id), remove_role(guild_id, user_id, role_id), "
        "create_invite(channel_id, max_age, max_uses, temporary), list_invites(guild_id), "
        "revoke_invite(invite_code), list_audit_log(guild_id, limit), "
        "member_info(guild_id, user_id), update_member(guild_id, user_id, nickname, "
        "timeout_minutes), kick_member(guild_id, user_id) [requires native approval or config opt-in], "
        "ban_member(guild_id, user_id) [requires native approval or config opt-in]. "
        "AutoMod: list_automod_rules(guild_id), get_automod_rule(guild_id, rule_id), "
        "create_automod_rule(guild_id, name, trigger_type, trigger_metadata?, automod_actions, enabled?, exempt_roles?, exempt_channels?), "
        "update_automod_rule(guild_id, rule_id, ...), delete_automod_rule(guild_id, rule_id). "
        "Events: list_scheduled_events(guild_id), get_scheduled_event(guild_id, event_id), "
        "create_scheduled_event(guild_id, name, entity_type, scheduled_start_time, scheduled_end_time?, channel_id?, location?, description?), "
        "update_scheduled_event(guild_id, event_id, ...), delete_scheduled_event(guild_id, event_id), "
        "list_event_users(guild_id, event_id, limit?, before? or after?). "
        "list_bans(guild_id, limit?, before? or after?), get_ban(guild_id, user_id), unban_member(guild_id, user_id, reason?). "
        "Read-only reports: audit_server_security(guild_id, private_channel_ids?, report_limit?), analyze_server(guild_id, inactive_days?, report_limit?). "
        "For member_info use the actual guild and user snowflake IDs; do not guess or retry Unknown Member unchanged. "
        "Sensitive registered tool calls use the native Hermes approval gate unless a destructive action is explicitly preauthorized. Every mutating action accepts dry_run:true to preview without executing. Operator scope may deny actions or resources; a preview is not authorization. For complex administration or uncertain writes, load the skill discord-server-admin:administering-discord if available."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "list_guilds", "get_guild", "list_roles", "reorder_roles", "member_info", "inspect_permissions", "inspect_hierarchy", "inspect_capabilities",
                    "create_role", "update_role", "delete_role",
                    "assign_role", "remove_role",
                    "create_invite", "list_invites", "revoke_invite", "list_audit_log",
                    "update_member", "kick_member", "ban_member",
                    *sorted(AUTOMOD_ACTIONS), *sorted(EVENT_ACTIONS), *sorted(BAN_ACTIONS), *sorted(REPORT_ACTIONS), *sorted(STRUCTURE_ACTIONS),
                ],
            },
            "guild_id": {"type": "string"},
            "channel_id": {"type": ["string", "null"]},
            "role_id": {"type": "string"},
            "desired_structure": {"type": "object", "description": "Version 1 structural definition; see bundled skill reference", "properties": {
                "version": {"type": "integer", "enum": [1]}, "guild_id": {"type": "string"},
                "roles": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "string"}, "key": {"type": "string"}, "name": {"type": "string"},
                    "permissions": {"type": "string"}, "hoist": {"type": "boolean"}, "mentionable": {"type": "boolean"},
                    "managed": {"type": "boolean"}, "position": {"type": "integer"}}, "additionalProperties": False}},
                "channels": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "string"}, "key": {"type": "string"}, "name": {"type": "string"},
                    "type": {"type": "integer"}, "parent_id": {"type": ["string", "null"]}, "parent_key": {"type": "string"},
                    "position": {"type": "integer"}, "overwrite_digest": {"type": "string"}}, "additionalProperties": False}}
                }, "required": ["version"], "additionalProperties": False},
            "plan_id": {"type": "string", "description": "Exact SHA-256 identifier returned by plan_server_structure"},
            "private_channel_ids": {"type": "array", "maxItems": 100, "items": {"type": "string"}, "description": "Optional channels expected to be private from @everyone"},
            "inactive_days": {"type": "integer", "minimum": 1, "maximum": 365, "description": "Activity hint threshold, default 30"},
            "report_limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Maximum detail rows per report section, default 100"},
            "event_id": {"type": "string"},
            "entity_type": {"type": "integer", "enum": [1, 2, 3], "description": "1 stage, 2 voice, 3 external"},
            "scheduled_start_time": {"type": "string"},
            "scheduled_end_time": {"type": "string"},
            "location": {"type": "string"},
            "description": {"type": ["string", "null"]},
            "status": {"type": "integer", "enum": [1, 2, 3, 4]},
            "before": {"type": "string"},
            "after": {"type": "string"},
            "rule_id": {"type": "string"},
            "trigger_type": {"type": "integer", "enum": [1, 3, 4, 5, 6]},
            "event_type": {"type": "integer", "enum": [1, 2]},
            "trigger_metadata": {"type": "object", "properties": {
                "keyword_filter": {"type": "array", "items": {"type": "string"}},
                "regex_patterns": {"type": "array", "items": {"type": "string"}},
                "presets": {"type": "array", "items": {"type": "integer"}},
                "allow_list": {"type": "array", "items": {"type": "string"}},
                "mention_total_limit": {"type": "integer"},
                "mention_raid_protection_enabled": {"type": "boolean"}}, "additionalProperties": False},
            "automod_actions": {"type": "array", "items": {"type": "object", "required": ["type"],
                "properties": {"type": {"type": "integer", "enum": [1, 2, 3, 4]},
                    "metadata": {"type": "object", "properties": {"channel_id": {"type": "string"},
                        "duration_seconds": {"type": "integer"}, "custom_message": {"type": ["string", "null"]}},
                        "additionalProperties": False}}, "additionalProperties": False}},
            "enabled": {"type": "boolean"},
            "exempt_roles": {"type": "array", "items": {"type": "string"}},
            "exempt_channels": {"type": "array", "items": {"type": "string"}},
            "implicit": {"type": "boolean", "description": "inspect_permissions: request implicit masking for channel permissions (default true; not applied to bot members)"},
            "user_id": {"type": "string"},
            "name": {"type": "string"},
            "color": {"type": ["string", "integer"], "description": "Six-digit hex color, e.g. '#5865F2', or RGB integer"},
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
            "nickname": {"type": ["string", "null"], "description": "Set a nickname; null clears it"},
            "timeout_minutes": {"type": "number", "description": "0 clears an existing timeout"},
            "reason": {"type": "string", "maxLength": 512, "description": "Audit log reason for supported role, member, AutoMod and event mutations"},
            "delete_message_seconds": {"type": "integer"},
            "dry_run": {"type": "boolean"},
        },
        "required": ["action"],
    },
}


def _registered_channels_handler(args: Dict[str, Any], **kwargs: Any) -> str:
    return _scoped_handler(_channels_impl, _CHANNELS_SCHEMA, args, native_approval=True)


def _registered_roles_handler(args: Dict[str, Any], **kwargs: Any) -> str:
    return _scoped_handler(_roles_members_impl, _ROLES_MEMBERS_SCHEMA, args, native_approval=True)


def register(ctx: Any) -> None:
    """Plugin entry point — register both Discord admin tools."""
    ctx.register_tool(
        name="discord_channels",
        toolset="discord_channels",
        schema=_CHANNELS_SCHEMA,
        handler=_registered_channels_handler,
        requires_env=["DISCORD_BOT_TOKEN"],
        emoji="🗂️",
        description="Discord channels, threads, messages, webhooks, and permission overwrites",
    )
    ctx.register_tool(
        name="discord_roles_members",
        toolset="discord_roles_members",
        schema=_ROLES_MEMBERS_SCHEMA,
        handler=_registered_roles_handler,
        requires_env=["DISCORD_BOT_TOKEN"],
        emoji="🎭",
        description="Discord server discovery, roles and member management",
    )
    register_skill = getattr(ctx, "register_skill", None)
    if callable(register_skill):
        register_skill(
            "administering-discord",
            Path(__file__).parent / "skills" / "administering-discord" / "SKILL.md",
            "Administer Discord servers, roles, channels, threads and moderation; compose and redesign polished embeds, announcements, release notes and rich messages.",
        )
