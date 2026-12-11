
"""Operator-owned action and resource allowlists for Discord administration."""

from typing import Any, TypeGuard

READ_ACTIONS = frozenset({
    "list_guilds", "get_guild",
    "list_channels", "list_categories", "get_channel", "list_channel_permissions",
    "list_webhooks", "list_messages", "get_message", "list_roles", "member_info", "list_invites",
    "list_audit_log", "inspect_permissions", "inspect_hierarchy", "inspect_capabilities",
    "list_active_threads", "list_archived_threads", "list_thread_members", "list_forum_tags", "list_automod_rules", "get_automod_rule",
    "list_scheduled_events", "get_scheduled_event", "list_event_users",
    "list_bans", "get_ban", "list_reaction_users", "audit_server_security", "analyze_server", "export_server_structure", "plan_server_structure",
})
CHANNEL_ACTIONS = frozenset({
    "get_channel", "list_channel_permissions", "update_channel", "archive_channel",
    "delete_channel", "set_channel_permission", "remove_channel_permission",
    "create_webhook", "list_webhooks", "send_message", "edit_message", "delete_message",
    "list_messages", "get_message", "create_thread", "create_invite", "list_archived_threads",
    "update_thread", "list_thread_members", "join_thread", "leave_thread",
    "add_thread_member", "remove_thread_member",
    "list_forum_tags", "create_forum_tag", "update_forum_tag", "delete_forum_tag", "update_forum", "set_post_tags",
    "add_reaction", "remove_own_reaction", "remove_user_reaction", "list_reaction_users", "bulk_delete_messages",
})
GUILD_ACTIONS = frozenset({
    "get_guild", "list_channels", "list_categories", "create_category", "create_channel",
    "reorder_channels", "list_roles", "reorder_roles", "member_info", "create_role",
    "update_role", "delete_role", "assign_role", "remove_role", "list_invites",
    "list_audit_log", "update_member", "kick_member", "ban_member", "inspect_hierarchy",
    "list_active_threads", "list_automod_rules", "get_automod_rule",
    "create_automod_rule", "update_automod_rule", "delete_automod_rule",
    "list_scheduled_events", "get_scheduled_event", "list_event_users",
    "create_scheduled_event", "update_scheduled_event", "delete_scheduled_event",
    "list_bans", "get_ban", "unban_member", "audit_server_security", "analyze_server",
    "export_server_structure", "plan_server_structure", "apply_server_structure",
})
INDIRECT_ACTIONS = frozenset({"delete_webhook", "revoke_invite"})
ACTIONS = CHANNEL_ACTIONS | GUILD_ACTIONS | INDIRECT_ACTIONS | {"list_guilds", "inspect_permissions", "inspect_capabilities"}


class ScopeError(ValueError):
    """A safe authorization diagnostic."""


def is_snowflake(value: Any) -> TypeGuard[str]:
    return (isinstance(value, str) and 1 <= len(value) <= 20 and value.isascii()
            and value.isdecimal() and value[0] != "0" and int(value) < 1 << 64)


class Scope:
    def __init__(self, config):
        if not isinstance(config, dict):
            raise ScopeError("Invalid administrative configuration.")
        raw = config.get("scope", {})
        if not isinstance(raw, dict) or set(raw) - {
            "allowed_actions", "allowed_guild_ids", "allowed_channel_ids"
        }:
            raise ScopeError("Invalid administrative scope configuration.")
        self.actions = self._parse(raw, "allowed_actions", lambda item: isinstance(item,str) and item in ACTIONS)
        self.guilds = self._parse(raw, "allowed_guild_ids", is_snowflake)
        self.channels = self._parse(raw, "allowed_channel_ids", is_snowflake)

    @staticmethod
    def _parse(raw, key, valid):
        if key not in raw:
            return None
        values = raw[key]
        if not isinstance(values, list) or not all(valid(item) for item in values):
            raise ScopeError(f"Invalid administrative scope: {key}.")
        return frozenset(values)

    @staticmethod
    def _require(value, allowed, resource):
        if not is_snowflake(value):
            raise ScopeError(f"Scope requires a valid {resource} ID.")
        if allowed is not None and value not in allowed:
            raise ScopeError(f"Administrative scope denies this {resource}.")

    def authorize(self, action, args, request):
        if action not in ACTIONS:
            # The handler reports unknown actions without making requests.
            return True
        if self.actions is not None and action not in self.actions:
            raise ScopeError("Administrative scope denies this action.")
        if self.guilds is None and self.channels is None:
            return True
        if self.guilds == frozenset() or self.channels == frozenset():
            raise ScopeError("Administrative resource scope is empty.")
        if action == "list_guilds":
            if self.channels is not None:
                raise ScopeError("Administrative channel scope denies guild discovery.")
            if self.guilds is not None and "after" in args:
                raise ScopeError("Guild discovery cursors are unavailable under a guild allowlist.")
            return True
        preview = args.get("dry_run") is True and action not in READ_ACTIONS
        guild_action = action in GUILD_ACTIONS or (
            action in {"inspect_permissions", "inspect_capabilities"} and not args.get("channel_id"))
        if self.channels is not None and (
            guild_action or action in {
                "create_thread", "delete_channel", "set_channel_permission", "remove_channel_permission",
                "list_archived_threads", "create_forum_tag", "update_forum_tag", "delete_forum_tag", "update_forum", "set_post_tags"
            } or (action == "update_channel" and args.get("position") is not None)
        ):
            raise ScopeError("Administrative channel scope denies this wider operation.")
        if guild_action:
            self._require(args.get("guild_id"), self.guilds, "guild")
        elif action not in INDIRECT_ACTIONS:
            self._require(args.get("channel_id"), self.channels, "channel")
        # Validate destination IDs before any discovery request.
        dest = None
        if action in {"create_channel", "update_channel", "archive_channel"}:
            dest = args.get("archive_category_id" if action == "archive_channel" else "category_id")
            if dest is not None:
                self._require(dest, self.channels, "channel")
        if preview:
            # No Discord I/O in previews, even when resource ownership is unknown.
            return guild_action and dest is None

        def resolve_channel(channel_id):
            self._require(channel_id, self.channels, "channel")
            obj = request("GET", f"/channels/{channel_id}")
            if not isinstance(obj, dict) or obj.get("id") != channel_id or type(obj.get("type")) is not int:
                raise ScopeError("Discord did not confirm the channel identity.")
            self._require(obj.get("guild_id"), self.guilds, "guild")
            return obj

        guild_id = args.get("guild_id") if guild_action else None
        if action in INDIRECT_ACTIONS:
            if action == "delete_webhook":
                resource_id = args.get("webhook_id")
                self._require(resource_id, None, "webhook")
                obj = request("GET", f"/webhooks/{resource_id}")
                if not isinstance(obj, dict) or obj.get("id") != resource_id:
                    raise ScopeError("Discord did not confirm the webhook identity.")
                channel_id = obj.get("channel_id")
                claimed_guild = obj.get("guild_id")
            else:
                code = args.get("invite_code")
                if not isinstance(code, str) or not code:
                    raise ScopeError("Scope requires an invite code.")
                obj = request("GET", f"/invites/{code}")
                if not isinstance(obj, dict) or obj.get("code") != code:
                    raise ScopeError("Discord did not confirm the invite identity.")
                channel = obj.get("channel")
                guild = obj.get("guild")
                channel_id = channel.get("id") if isinstance(channel, dict) else None
                claimed_guild = guild.get("id") if isinstance(guild, dict) else None
            confirmed = resolve_channel(channel_id)
            if claimed_guild is not None and claimed_guild != confirmed["guild_id"]:
                raise ScopeError("Discord returned inconsistent resource ownership.")
        elif not guild_action:
            source = resolve_channel(args.get("channel_id"))
            guild_id = source["guild_id"]
            if self.channels is not None and source["type"] == 4 and action not in READ_ACTIONS:
                raise ScopeError("Administrative channel scope denies category mutations.")
        if dest is not None:
            category = resolve_channel(dest)
            if category["guild_id"] != guild_id or category["type"] != 4:
                raise ScopeError("Destination must be a category in the same authorized guild.")
        return True
