# Hermes Discord Server Admin

[![test](https://github.com/isyuricunha/hermes-discord-server-admin/actions/workflows/test.yml/badge.svg)](https://github.com/isyuricunha/hermes-discord-server-admin/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Hermes Agent plugin](https://img.shields.io/badge/Hermes%20Agent-plugin-6f42c1)](https://github.com/NousResearch/hermes-agent)
[![No core patches](https://img.shields.io/badge/core%20files-not%20patched-brightgreen)](SECURITY.md)

Hermes-native Discord server administration: channels, categories,
ordering, webhooks, per-channel permission overwrites (RBAC), roles
(name, color, permissions, hoist, mentionable, ordering), invites, the
audit log, and member management. Implemented entirely through
Hermes's public `register_tool` plugin API (`hermes_cli/plugins.py`).
No Hermes core files are patched.

Fills the gap tracked at
[NousResearch/hermes-agent#22352](https://github.com/NousResearch/hermes-agent/issues/22352)
(open, two competing core PRs unmerged as of writing) as a standalone
plugin instead — survives `hermes update`, where a core patch wouldn't.

Complements, doesn't replace, Hermes's built-in `discord` /
`discord_admin` tools (read, messages, threads, basic role
assignment) — this plugin covers channel/category CRUD, permission
overwrites, webhooks, invites, audit log, and full role/member
management.

## Upstream and maintenance

This independently maintained fork of [Ryvexam/hermes-discord-server-admin-plugin](https://github.com/Ryvexam/hermes-discord-server-admin-plugin) preserves the original MIT license and author attribution. It extends Discord administration through public Hermes plugin APIs, without core patches. The original project remains the upstream source for compatible improvements.

## Two tools

### `discord_channels`

| Action | Description |
|---|---|
| `list_channels(guild_id)` | List all channels |
| `list_categories(guild_id)` | List categories only |
| `get_channel(channel_id)` | Read one guild channel or thread. Includes its type and parent, plus tag options and the tag requirement for forum and media channels. |
| `create_category(guild_id, name)` | Create a category |
| `create_channel(guild_id, name, type, category_id?, topic?, position?, nsfw?, slowmode_seconds?, bitrate?, user_limit?)` | Create a channel (`text`, `voice`, `category`, `announcement`, `forum`, `stage`, `media`) |
| `update_channel(channel_id, name?, topic?, category_id?, position?, nsfw?, slowmode_seconds?, bitrate?, user_limit?)` | Rename, move, retopic, reposition, set voice/text-specific fields |
| `archive_channel(channel_id, archive_category_id?, prefix?)` | **Non-destructive**: renames (default prefix `archive-`) and optionally moves to an archive category — never deletes |
| `delete_channel(channel_id)` | Real deletion — **requires config opt-in**, see Security |
| `reorder_channels(guild_id, positions)` | Bulk reposition — `positions: [{id, position}, ...]` |
| `set_channel_permission(channel_id, target_id, target_type, allow?, deny?)` | Create/update a permission overwrite for a role or member |
| `remove_channel_permission(channel_id, target_id)` | Remove a permission overwrite |
| `list_channel_permissions(channel_id)` | Read a channel's overwrites |
| `create_webhook(channel_id, name)` | Create a webhook, returns its URL |
| `list_webhooks(channel_id)` / `delete_webhook(webhook_id)` | Read / remove webhooks |
| `send_message(channel_id, content?, file_path?, mention_user_ids?, mention_role_ids?, reply_to_message_id?)` | Post as this bot. `content` and/or a local `file_path` (image/file attachment, e.g. a chart, max 8MB) — at least one required. To tag someone: put `<@user_id>`/`<@&role_id>` in `content` **and** list that id in `mention_user_ids`/`mention_role_ids` — nothing pings otherwise, see Security |
| `create_thread(channel_id, name, type, content?, message_id?, applied_tags?)` | Start a public thread or a forum/media post. See [Create a thread](#create-a-thread) for fields and permissions. |
| `edit_message(channel_id, message_id, content)` | Edit this bot's own prior message |
| `delete_message(channel_id, message_id)` | Delete a message |
| `list_messages(channel_id, limit?)` | Read recent channel history (default 20) — useful before replying |

### `discord_roles_members`

| Action | Description |
|---|---|
| `list_roles(guild_id)` | List roles |
| `create_role(guild_id, name, color?, permissions?, hoist?, mentionable?)` | Create a role |
| `update_role(guild_id, role_id, name?, color?, permissions?, hoist?, mentionable?)` | Edit a role, incl. recoloring |
| `delete_role(guild_id, role_id)` | **Requires config opt-in** |
| `reorder_roles(guild_id, positions)` | Bulk reposition — `positions: [{id, position}, ...]` |
| `assign_role(guild_id, user_id, role_id)` / `remove_role(...)` | Grant/revoke a role |
| `create_invite(channel_id, max_age?, max_uses?, temporary?)` | Create an invite link |
| `list_invites(guild_id)` / `revoke_invite(invite_code)` | Read / revoke invites |
| `list_audit_log(guild_id, limit?)` | Read-only: recent server changes |
| `member_info(guild_id, user_id)` | Read a member's roles/nickname/timeout state |
| `update_member(guild_id, user_id, nickname?, timeout_minutes?)` | Rename or timeout a member (`timeout_minutes: 0` clears an existing timeout) |
| `kick_member(guild_id, user_id)` | **Requires config opt-in** |
| `ban_member(guild_id, user_id, delete_message_seconds?)` | **Requires config opt-in** |

**Every mutating action accepts `dry_run: true`** — returns the exact
HTTP method/path/body that *would* be sent, no API call made. Useful
for previewing a bulk reorganization (or a destructive action) before
committing, and works even when the action isn't opted into yet (see
Security).

## Create a thread

Call `get_channel` with the parent channel ID. Pass the reported parent
`type` to `create_thread`. All IDs must be strings. The bot needs access
to the parent channel, and the thread is visible to people who can view it.

- `text`: Starts a public thread. Omit `message_id` for a standalone thread.
  Starting one from an existing message is also supported.
- `announcement`: Requires the `message_id` of an existing message in the
  parent channel. The plugin does not post a new announcement.
- `forum` or `media`: Requires `content`. The thread and its first message
  are created together. If `requires_tag` is true, pass an `applied_tags`
  array with at least one ID from `available_tags` (up to five).

For text and announcement channels, the bot needs `CREATE_PUBLIC_THREADS`
to create the thread and `SEND_MESSAGES_IN_THREADS` if you include a
starter `content` message. For forum and media posts it needs `SEND_MESSAGES`
in the parent channel. Discord enforces tag permissions separately.

`name` must be between 1 and 100 characters, and `content` can be up to
2,000 characters. The starter accepts text only and never pings mentions.
Use `dry_run: true` to preview the write without contacting Discord. The
preview cannot check live channel permissions or tags. In a text or
announcement channel with starter content, `follow_up` shows the separate
request that would send the message inside the thread.

A successful call returns `thread_id` and `thread_url`, plus `message_id`
if starter content was sent. Read back the thread with `get_channel` and
check the message ID with `list_messages`. If the action returns
`retry_safe: false`, do not recreate the thread. Check the channel first.
If a thread ID is already returned, inspect its messages before deciding
whether to send the starter text separately.

## Install

```bash
hermes plugins install isyuricunha/hermes-discord-server-admin
```

Uses the same `DISCORD_BOT_TOKEN` your Discord gateway already has —
no separate credential. Enable the tools (per platform, since Discord
server management only makes sense on the `discord` surface):

```bash
hermes tools enable discord_channels discord_roles_members --platform discord
```

The bot's actual Discord permissions still gate what it can do
server-side — inviting it with `Manage Channels` / `Manage Roles`
(and placing its role above any role it needs to manage) is still
required regardless of this plugin being installed.

## Permission names

`allow`/`deny`/`permissions` accept friendly names instead of raw
bitfields: `create_instant_invite`, `kick_members`, `ban_members`,
`administrator`, `manage_channels`, `manage_guild`, `add_reactions`,
`view_audit_log`, `view_channel`, `send_messages`, `manage_messages`,
`embed_links`, `attach_files`, `read_message_history`,
`mention_everyone`, `use_external_emojis`, `connect`, `speak`,
`mute_members`, `deafen_members`, `move_members`, `manage_roles`,
`manage_webhooks`, `send_messages_in_threads`. A raw integer bitfield
is also accepted (`raw_permissions`, `raw_allow`, `raw_deny`) for
anything not in that list — logged distinctly so it's easy to spot in
a review.

## Security model

| Concern | Handling |
|---|---|
| Credential | `DISCORD_BOT_TOKEN` (env) only — never accepted from a tool call. |
| Destructive actions | `delete_channel`, `delete_role`, `kick_member`, `ban_member` are **deny-by-default**. Only run when explicitly named in `discord_server_admin.destructive_actions` (list or comma-separated string) in `config.yaml`. |
| Preview before committing | Every mutating action supports `dry_run: true` — including the four gated ones, since a dry run makes no real API call and is safe to preview before deciding to enable it. |
| Permission grants | Validated against a fixed name→bit map by default; a raw bitfield override is accepted but logged distinctly (`raw_permissions`/`raw_allow`/`raw_deny`), so a reviewer scanning logs can spot when one was used. |
| Rate limiting | A 429 is retried once after sleeping for Discord's own `Retry-After` — relevant for bulk reorganizations (many channels/roles touched in one operation). |
| Mentions | `send_message` is deny-by-default on pings (`allowed_mentions.parse: []`) — a target only gets pinged if its id is explicitly passed in `mention_user_ids`/`mention_role_ids`, so message text alone can never trigger `@everyone`/`@here` or an accidental ping. |
| File uploads | `multipart/form-data`, capped at 8MB, no third-party dependency. Path must be a real local file — remote URLs aren't fetched. |
| Role hierarchy | Discord enforces this independently — the bot's own role must sit above any role it edits/assigns/deletes, or the API returns 403 regardless of this plugin's config. 403s are enriched with a hint pointing at the likely missing permission or hierarchy issue. |

## Testing

```bash
pip install pytest
pytest tests/
```

No bot token or network access needed — all HTTP calls are mocked.

## Repo layout

`plugin.yaml` and `__init__.py` sit at the repo root (not in a
subfolder) — matches how `hermes plugins install <ref>` resolves a
plugin when no subdirectory is specified.

## Releases and contributions

The fork uses Conventional Commits and Python Semantic Release. The CI matrix validates supported Python versions before a release on the fork’s main branch. Versions in the package metadata and Hermes manifest are stamped together; releases are published on GitHub, not PyPI. Use the upstream remote to review compatible changes before incorporating them.

## License

MIT — see [LICENSE](LICENSE).
