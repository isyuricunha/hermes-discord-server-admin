# Changelog

<!-- version list -->

## v1.3.0 (2026-11-28)

### Continuous Integration

- Automate semantic versioning and GitHub releases
  ([`328b07d`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/328b07d4579aef5424c38f795d327ce38bf63039))

### Features

- Support Discord threads and forum posts
  ([`ef30dd5`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/ef30dd50cbe6e499e334da8626bc74b5942ddba7))


## 1.2.0 — 2026-07-31

Messages. Kanban/cron-triggered agent runs execute under the `cli`
platform surface, which never had Discord's built-in message tools —
until now, an agent working a background task had no way to actually
post to a channel, only administer it.

- `discord_channels`: `send_message` (content and/or a local
  `file_path` attachment — e.g. a chart/image the agent just
  generated — plus optional `reply_to_message_id`), `edit_message`,
  `delete_message`, `list_messages` (read recent history for
  context/continuity).
- Mentions are deny-by-default per call: nothing pings unless the
  target id is explicitly passed in `mention_user_ids`/
  `mention_role_ids`, so a message's own text can never trigger
  `@everyone`/`@here`.
- File uploads use real `multipart/form-data` (Discord requires this
  shape for attachments — a JSON body can't carry file bytes), capped
  at 8MB, no third-party dependency.
- 89 unit tests (up from 69), still fully mocked — including a real
  multipart-body assertion for the upload path.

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
