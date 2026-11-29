"""Adapter to the native Hermes tool approval gate, with exact operation keys."""
import hashlib
import json
import logging
from dataclasses import dataclass
from .permissions import PERMISSION_BITS
from .admin_common import AdminError
from .scope import is_snowflake

logger = logging.getLogger(__name__)

SENSITIVE_PERMISSIONS = frozenset({
    "administrator", "manage_guild", "manage_roles", "manage_channels",
    "manage_webhooks", "ban_members", "kick_members", "moderate_members",
})
SENSITIVE_MASK = sum(PERMISSION_BITS[name] for name in SENSITIVE_PERMISSIONS)
KNOWN_MASK = sum(PERMISSION_BITS.values())


def elevated(bits):
    return bool(bits & (SENSITIVE_MASK | ~KNOWN_MASK))


def approval_key(tool_name, args, evidence=None):
    # No text, credentials, or IDs are persisted in plaintext by the rule key.
    body = json.dumps([tool_name, args, evidence], sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return "discord-server-admin:v1:" + hashlib.sha256(body.encode()).hexdigest()


@dataclass(frozen=True)
class ApprovalDecision:
    approved: bool
    outcome: str


_REFUSALS = {
    "denied": "The user denied this Discord operation.",
    "timeout": "The approval request expired without a response.",
    "notify_failed": "The approval panel could not be delivered.",
    "cancelled": "The approval request was withdrawn before consent.",
    "unrecognized_answer": "The approval answer was not recognized.",
    "blocked": "The native approval policy blocked this operation.",
    "unavailable": "Native approval is unavailable for this operation.",
    "no_interactive_context": "No interactive approval surface is available.",
    "invalid_response": "The native approval gate returned an invalid response.",
    "adapter_error": "The native approval integration failed.",
}


def approval_error(decision):
    outcome = decision.outcome if decision.outcome in _REFUSALS else "unavailable"
    return {
        "error": _REFUSALS[outcome] + " No change was made by this operation. Do not retry or bypass the approval gate.",
        "approval_outcome": outcome, "executed": False, "retry_safe": False,
    }


def request_native_approval(tool_name, args, reason, evidence=None):
    """Use the host's real gate; older or unattended hosts fail closed.

    The gate is called at the handler boundary, after scope checks, rather
    than relying on a pre-hook decision that does not carry a trusted grant
    into the handler. Presence is a version-sensitive Hermes adapter.
    """
    stage = "import"
    try:
        from tools.approval import request_tool_approval, is_approval_bypass_active, _presence
        stage = "bypass_check"
        # The canonical Hermes gate owns the operator's approval policy.
        # Presence is required when that policy calls for interactive approval.
        host_policy = is_approval_bypass_active()
        stage = "presence_check"
        if not host_policy:
            _, cli, gateway, ask = _presence()
            if not (cli or gateway or ask):
                logger.warning("Discord approval blocked: no interactive approval context")
                return ApprovalDecision(False, "no_interactive_context")
        stage = "native_gate"
        # Resolve display-only metadata lazily; explicit host policy needs no
        # additional REST reads or card text. The operation key stays exact.
        display_reason = reason(not host_policy) if callable(reason) else reason
        result = request_tool_approval(tool_name, display_reason, rule_key=approval_key(tool_name,args,evidence))
        if not isinstance(result, dict) or type(result.get("approved")) is not bool:
            outcome = "invalid_response"
        elif result["approved"] is True:
            return ApprovalDecision(True, "approved")
        else:
            outcome = result.get("outcome")
            if not isinstance(outcome, str) or outcome not in _REFUSALS:
                outcome = "unavailable"
        logger.warning("Discord approval blocked: native gate outcome=%s", outcome)
        return ApprovalDecision(False, outcome)
    except Exception as exc:
        # Do not log exception text, payloads, session keys, or credentials.
        logger.warning("Discord approval blocked: adapter failure at %s (%s)", stage, type(exc).__name__)
        return ApprovalDecision(False, "adapter_error")


def role_evidence(guild, role, request):
    if not is_snowflake(guild) or not is_snowflake(role):
        raise AdminError("A valid guild and role ID are required.")
    data=request("GET",f"/guilds/{guild}/roles/{role}")
    if not isinstance(data,dict) or data.get("id")!=role:
        raise AdminError("Discord did not confirm the target role.")
    raw=data.get("permissions")
    if not isinstance(raw,str) or not raw.isascii() or not raw.isdecimal() or len(raw)>39:
        raise AdminError("Discord did not confirm the role permissions.")
    return int(raw)


def _display_name(value):
    # Omit instead of rewriting suspicious labels: never allow newlines,
    # control characters, links, formatting, mentions or bidi overrides.
    if isinstance(value, str) and 0 < len(value) <= 100 and value.strip() and all(
            c.isalnum() or c in " _-" for c in value):
        return value
    return None


def _metadata(request, route, target, guild=None):
    if request is None:
        return {}
    try:
        row = request("GET", route)
        if not isinstance(row, dict) or row.get("id") != target:
            return {}
        if guild is not None and row.get("guild_id", guild) != guild:
            return {}
        return row
    except Exception:
        # Presentation metadata is best effort; the exact ID remains visible.
        return {}


def description(action,args,evidence=None, *, request=None, steps=None):
    labels = {
        "delete_channel": ("Permanently delete channel", "The channel is removed permanently; its history may be lost."),
        "delete_role": ("Permanently delete role", "The role is removed from the server and its member assignments are lost."),
        "kick_member": ("Remove member from server", "The member is removed but can rejoin with a valid invitation."),
        "ban_member": ("Ban member from server", "The member cannot rejoin while the ban is active."),
        "bulk_delete_messages": ("Permanently delete selected messages", "Only the explicitly selected messages are submitted for deletion."),
        "create_channel": ("Create channel with elevated permission overwrites", "The new channel will have the specified role/member permissions."),
        "create_category": ("Create category with elevated permission overwrites", "The new category will have the specified role/member permissions."),
        "create_role": ("Create role with elevated permissions", "A new role will carry privileged permissions."),
        "update_role": ("Set elevated role permissions", "The role's permissions will change; existing holders may gain access."),
        "set_channel_permission": ("Grant elevated channel permissions", "The channel permission overwrite will change."),
        "assign_role": ("Assign elevated role", "The member will receive a role with privileged permissions."),
        "apply_server_structure": ("Apply sensitive structural changes", "Role permissions or channel visibility may change. No automatic deletion or rollback."),
    }
    label, impact = labels[action]
    parts = ["Discord administration: " + label]
    channel_id, guild_id, role_id = (args.get(k) for k in ("channel_id","guild_id","role_id"))
    if is_snowflake(channel_id):
        row = _metadata(request, f"/channels/{channel_id}", channel_id, guild_id if is_snowflake(guild_id) else None)
        name = _display_name(row.get("name"))
        if name:
            parts.append("Channel: " + name)
        parts.append("Channel ID: " + channel_id)
        if not is_snowflake(guild_id) and is_snowflake(row.get("guild_id")):
            guild_id = row["guild_id"]
        if action == "delete_channel" and row.get("type") == 4:
            impact = "The category is removed permanently; child channels are not deleted."
    if is_snowflake(guild_id):
        parts.append("Server ID: " + guild_id)
    if is_snowflake(role_id):
        row = _metadata(request, f"/guilds/{guild_id}/roles/{role_id}", role_id) if is_snowflake(guild_id) else {}
        name = _display_name(row.get("name"))
        if name:
            parts.append("Role: " + name)
        parts.append("Role ID: " + role_id)
    if action in ("create_channel", "create_category"):
        name = _display_name(args.get("name"))
        if name:
            parts.append("Proposed name: " + name)
        parts.append(f"Permission overwrites: {len(args.get('permission_overwrites', []))}")
    if action in ("create_role","update_role"):
        name = _display_name(args.get("name"))
        if name and request is not None:
            parts.append("Proposed role name: " + name)
    for field, label_ in (("user_id","Member ID"),("target_id","Overwrite target ID")):
        if is_snowflake(args.get(field)):
            parts.append(label_ + ": " + args[field])
    if action == "bulk_delete_messages":
        values = args.get("message_ids", [])
        if isinstance(values,list):
            parts.append(f"Messages: {len(values)}")
            if len(values)<=10 and all(is_snowflake(v) for v in values):
                parts.append("Message IDs: " + ", ".join(values))
    if action == "ban_member" and type(args.get("delete_message_seconds")) is int:
        parts.append(f"History deletion window: {args['delete_message_seconds']} seconds")
    if evidence is not None:
        names = sorted(name for name,bit in PERMISSION_BITS.items() if evidence&bit)
        parts.append("Permissions: " + (", ".join(names) or "none"))
        if evidence & ~KNOWN_MASK:
            parts.append("Additional unknown permission bits are present.")
    if action == "apply_server_structure":
        if steps is not None:
            parts.append(f"Planned changes: {len(steps)}")
        pid=args.get("plan_id")
        if isinstance(pid,str) and len(pid)==64 and all(c in "0123456789abcdef" for c in pid):
            parts.append("Plan ID: " + pid)
    parts.append("Impact: " + impact)
    return "\n".join(parts)
