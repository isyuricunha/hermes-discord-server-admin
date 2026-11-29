"""Adapter to the native Hermes tool approval gate, with exact operation keys."""
import hashlib
import json
import logging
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
                return False
        stage = "native_gate"
        result = request_tool_approval(tool_name, reason, rule_key=approval_key(tool_name,args,evidence))
        if not isinstance(result, dict) or result.get("approved") is not True:
            outcome = result.get("outcome") if isinstance(result, dict) else None
            if outcome not in ("denied", "timeout", "notify_failed", "cancelled", "blocked", "unrecognized_answer"):
                outcome = "pending_or_unavailable" if isinstance(result, dict) and result.get("pending_approval") else "unavailable"
            logger.warning("Discord approval blocked: native gate outcome=%s", outcome)
            return False
        # This path is reached only after an affirmative native decision.
        return result.get("approved") is True
    except Exception as exc:
        # Do not log exception text, payloads, session keys, or credentials.
        logger.warning("Discord approval blocked: adapter failure at %s (%s)", stage, type(exc).__name__)
        return False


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


def description(action,args,evidence=None):
    # Fixed labels and validated IDs only. Never render message content,
    # untrusted resource names, invite URLs or other arbitrary strings.
    labels={
        "delete_channel":"Permanently delete channel",
        "delete_role":"Permanently delete role",
        "kick_member":"Remove member from server",
        "ban_member":"Ban member from server",
        "bulk_delete_messages":"Permanently delete selected messages",
        "create_role":"Create role with elevated permissions",
        "update_role":"Set elevated role permissions",
        "set_channel_permission":"Grant elevated channel permissions",
        "assign_role":"Assign elevated role",
        "apply_server_structure":"Apply sensitive structural changes",
    }
    parts=[labels[action]]
    for field in ("guild_id","channel_id","role_id","user_id","target_id"):
        if is_snowflake(args.get(field)):parts.append(f"{field}: {args[field]}")
    if action=="bulk_delete_messages":
        values=args.get("message_ids",[])
        if isinstance(values,list):
            parts.append(f"{len(values)} selected message IDs")
            # Display exact selection when small, otherwise bind all by hash.
            if len(values)<=10 and all(is_snowflake(v) for v in values):parts.append(", ".join(values))
    if action=="ban_member" and type(args.get("delete_message_seconds")) is int:
        parts.append(f"message history deletion: {args['delete_message_seconds']} seconds")
    if evidence is not None:
        parts.append("permissions: "+", ".join(sorted(name for name,bit in PERMISSION_BITS.items() if evidence&bit)))
    if action=="apply_server_structure":
        pid=args.get("plan_id")
        if isinstance(pid,str) and len(pid)==64 and all(c in "0123456789abcdef" for c in pid):parts.append("plan: "+pid)
    return "; ".join(parts)
