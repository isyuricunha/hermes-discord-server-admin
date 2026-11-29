
"""Advisory capability discovery; never changes permissions or tool registration."""

from .permissions import PERMISSION_BITS, decode_permissions
from .scope import is_snowflake


class CapabilityError(ValueError):
    """A safe diagnostic for invalid Discord metadata."""


_INTENTS = {"presences": (12, 13), "guild_members": (14, 15), "message_content": (18, 19)}
_GUILD_CHECKS = {
    "manage_guild": ("manage_guild",),
    "manage_channels": ("manage_channels",),
    "manage_roles": ("manage_roles",),
    "manage_nicknames": ("manage_nicknames",),
    "kick_members": ("kick_members",),
    "ban_members": ("ban_members",),
    "moderate_members": ("moderate_members",),
    "view_audit_log": ("view_audit_log",),
    "manage_automod": ("manage_guild",),
    "automod_timeout": ("manage_guild", "moderate_members"),
    "create_external_event": ("create_events",),
    "manage_other_external_events": ("manage_events",),
}
_THREAD_TYPES = frozenset({10, 11, 12})
_MESSAGE_TYPES = frozenset({0, 2, 5, 10, 11, 12, 13})


def _application_intents(application, bot_id):
    if not isinstance(application, dict) or application.get("id") != bot_id:
        raise CapabilityError("Discord did not confirm application identity.")
    if "flags_new" in application:
        value = application["flags_new"]
        if not isinstance(value, str) or not 1 <= len(value) <= 128 or not value.isascii() or not value.isdecimal():
            raise CapabilityError("Discord returned invalid application flags.")
        flags = int(value)
    else:
        flags = application.get("flags")
        if type(flags) is not int or flags < 0:
            raise CapabilityError("Discord returned invalid application flags.")
    return {name: ("full" if flags & (1 << full) else "limited" if flags & (1 << limited)
                   else "not_indicated") for name, (full, limited) in _INTENTS.items()}


def _channel_checks(kind):
    checks = {"view_channel": ("view_channel",)}
    access = ("view_channel", "connect") if kind in (2, 13) else ("view_channel",)
    checks["manage_channel_or_thread"] = access + ("manage_threads" if kind in _THREAD_TYPES else "manage_channels",)
    if kind not in _THREAD_TYPES:
        checks["manage_permission_overwrites"] = access + ("manage_roles",)
    if kind in _MESSAGE_TYPES:
        send = access + ("send_messages_in_threads" if kind in _THREAD_TYPES else "send_messages",)
        checks.update({
            "read_message_history": access + ("read_message_history",),
            "send_messages": send,
            "attach_files": send + ("attach_files",),
            "embed_links": send + ("embed_links",),
            "manage_messages": access + ("manage_messages",),
            "add_new_reaction": access + ("read_message_history", "add_reactions"),
        })
    if kind == 2:
        checks["create_voice_event"] = ("view_channel", "connect", "create_events")
    if kind == 13:
        checks["create_stage_event"] = ("create_events", "manage_channels", "mute_members", "move_members")
    if kind in (0, 5):
        checks["create_public_thread"] = access + ("create_public_threads",)
    if kind in (15, 16):
        checks["create_forum_post"] = access + ("send_messages",)
    return checks


def _evaluate(checks, bits):
    result = {}
    for name, required in checks.items():
        missing = None if bits is None else [
            perm for perm in required
            if not (bits & PERMISSION_BITS["administrator"] or bits & PERMISSION_BITS[perm])
        ]
        result[name] = {
            "required_permissions": list(required),
            "permission_status": "unknown" if missing is None else "missing" if missing else "present",
            "missing_permissions": missing,
        }
    return result


def discover(args, request, recoverable):
    guild_id, channel_id = args.get("guild_id"), args.get("channel_id")
    if bool(guild_id) == bool(channel_id):
        raise CapabilityError("Provide exactly one of guild_id or channel_id.")
    bot = request("GET", "/users/@me")
    if not isinstance(bot, dict) or not is_snowflake(bot.get("id")) or bot.get("bot") is not True:
        raise CapabilityError("Discord did not confirm the current bot identity.")
    bot_id = bot["id"]
    result = {"success":True, "complete":True, "source":"discord_api", "bot_id":bot_id,
              "scope":"channel" if channel_id else "guild", "gateway_subscriptions":"unknown",
              "limitations":"Permission flags are advisory, not an execution guarantee. Role hierarchy, "
                            "channel type, thread state and membership, intents, policy and other "
                            "Discord constraints can still affect operations."}
    if channel_id:
        channel = request("GET", f"/channels/{channel_id}")
        if (not isinstance(channel, dict) or channel.get("id") != channel_id
                or not is_snowflake(channel.get("guild_id")) or type(channel.get("type")) is not int):
            raise CapabilityError("Discord did not confirm channel identity and ownership.")
        kind = channel["type"]
        result.update(guild_id=channel["guild_id"], channel_id=channel_id, channel_type=kind)
        if kind in _THREAD_TYPES:
            metadata = channel.get("thread_metadata")
            result["thread_state"] = {key: metadata.get(key) if isinstance(metadata, dict)
                                      and type(metadata.get(key)) is bool else None
                                      for key in ("archived", "locked")}
        checks = _channel_checks(kind)
        path = f"/channels/{channel_id}/permissions/member/{bot_id}"
    else:
        guild = request("GET", f"/guilds/{guild_id}")
        if not isinstance(guild, dict) or guild.get("id") != guild_id:
            raise CapabilityError("Discord did not confirm guild identity.")
        features = guild.get("features")
        if not isinstance(features, list) or not all(isinstance(f,str) for f in features):
            features = None
            result["complete"] = False
        result.update(guild_id=guild_id, guild_features=features)
        checks = _GUILD_CHECKS
        path = f"/guilds/{guild_id}/permissions/member/{bot_id}"
    issues = []
    try:
        permissions = decode_permissions(request("GET", path))
        bits = int(permissions["permissions"])
    except Exception as exc:
        if not isinstance(exc, ValueError) and not recoverable(exc):
            raise
        permissions, bits = None, None
        issues.append("Computed permissions could not be verified.")
    result.update(permissions=permissions, administrator=None if bits is None else bool(bits & PERMISSION_BITS["administrator"]),
                  capabilities=_evaluate(checks, bits))
    try:
        result["application_intents"] = _application_intents(request("GET", "/applications/@me"), bot_id)
    except Exception as exc:
        if not isinstance(exc, CapabilityError) and not recoverable(exc):
            raise
        result["application_intents"] = dict.fromkeys(_INTENTS, "unknown")
        issues.append("Application intent access could not be verified.")
    if issues:
        result["complete"] = False
        result["issues"] = issues
    return result
