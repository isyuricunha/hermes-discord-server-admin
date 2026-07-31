# Changelog

## 1.1.0 — 2026-07-31

Full server-management coverage.

- `discord_channels`: voice channel fields (`bitrate`, `user_limit`),
  text channel `slowmode_seconds` (rate_limit_per_user), thread
  `default_auto_archive_duration`, `reorder_channels` (bulk
  reposition), `create_webhook`/`list_webhooks`/`delete_webhook`.
- `discord_roles_members`: `reorder_roles` (bulk reposition),
  `create_invite`/`list_invites`/`revoke_invite`, `list_audit_log`
  (read-only).
- 69 unit tests (up from 55), still fully mocked.

## 1.0.0 — 2026-07-31

Initial release.

- `discord_channels`: list/create/update channels and categories,
  non-destructive `archive_channel` (rename + optional move, never
  deletes), gated `delete_channel`, channel-level permission overwrites
  (`set_channel_permission`/`remove_channel_permission`/
  `list_channel_permissions`).
- `discord_roles_members`: list/create/update roles (name, color,
  permissions, hoist, mentionable), gated `delete_role`, role
  assignment, member info, `update_member` (nickname/timeout), gated
  `kick_member`/`ban_member`.
- Security: bot token env-only, four destructive actions deny-by-default
  behind `discord_server_admin.destructive_actions` config opt-in,
  named-permission resolution with logged raw-bitfield escape hatch,
  `dry_run` preview on every mutating action (bypasses the destructive
  gate since it makes no real API call), 429 rate-limit retry with
  `Retry-After` respect.
- 55 unit tests, no network/bot token required to run them.
- Fills [NousResearch/hermes-agent#22352](https://github.com/NousResearch/hermes-agent/issues/22352)
  as a standalone plugin rather than a core patch.
