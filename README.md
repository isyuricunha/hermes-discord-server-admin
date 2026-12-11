# Hermes Discord Server Admin

[![CI](https://github.com/isyuricunha/hermes-discord-server-admin/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/isyuricunha/hermes-discord-server-admin/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/isyuricunha/hermes-discord-server-admin)](https://github.com/isyuricunha/hermes-discord-server-admin/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent) that lets your Discord bot organize servers, manage roles and permissions, create forum posts, and handle everyday moderation tasks from a conversation.

It adds two tools to Hermes through its public plugin API. Your existing Discord integration stays in place, and no Hermes core files need to be changed.

[Install](#install) · [Usage](#usage) · [Configuration](#configuration) · [Tool reference](docs/reference.md) · [Changelog](CHANGELOG.md)

## Purpose and use cases

Make Discord administration available through the native Hermes plugin interface while retaining the existing bot integration, authorization and Discord permission boundaries.

Typical use cases:

- Audit role permissions and channel overwrites before reorganizing a community.
- Create and arrange channels, categories, threads, and forum posts.
- Manage moderation workflows, member roles, and authorized server announcements.

## Features

| Area | What you can do |
| --- | --- |
| Server discovery | List the bot’s servers without a guild ID; inspect server details and approximate counts. |
| Channels and categories | List, create, rename, move, reorder, archive, and delete channels. |
| Threads and forums | Create public threads and forum/media posts; manage thread state, membership, forum tags and post tags; configure forum layout, sorting and defaults. |
| Messages | Read paginated history with author IDs, send, edit, delete, reply, compose rich embeds, send multiple local attachments, and mention selected users or roles. Message creation supports nonce deduplication. |
| Roles and permissions | Create, edit, reorder, assign, and remove roles; manage channel permission overwrites, inspect permissions calculated by Discord, and diagnose role hierarchy. |
| Members and moderation | Inspect members, set or clear nicknames and timeouts, kick, ban, inspect bans, and unban. Manage reactions and explicitly selected recent messages. |
| AutoMod | List, create, edit, enable, disable, and delete native moderation rules. |
| Scheduled events | Manage voice, stage and external events, including status and subscriber lists. |
| Security audit | Review privileged roles, default-role visibility, category mismatches, incoming webhooks and guild security settings. |
| Server analytics | Inspect approximate member and online counts, role membership totals, channel types and activity hints. |
| Server as Code | Export versioned role/channel snapshots, preview structural changes, and apply a fresh, reviewed plan without deleting unrelated resources. |
| Invites, webhooks, and auditing | Create, list, and revoke invites; manage webhooks; inspect the server audit log. |

## Install

### Requirements

- Hermes Agent with its plugin manager and Discord integration configured. See the [Hermes plugin guide](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins).
- A Discord bot token already configured as `DISCORD_BOT_TOKEN` in the Hermes profile.
- The bot must belong to the target server and have the permissions needed for the requested actions.

The plugin has no additional Python runtime dependencies. Its test matrix covers Python 3.10 through 3.14.

### Quick start

Install and enable the plugin in the Hermes profile that runs your Discord bot:

```bash
hermes plugins install isyuricunha/hermes-discord-server-admin --enable
hermes tools enable discord_channels discord_roles_members --platform discord
hermes tools list --platform discord
```

Check that both toolsets are enabled. Start a new Discord conversation/session so Hermes loads the registered Python tools. If Hermes reports a security caution for the external repository, review the findings before accepting installation.

Ask your bot to list the channels and categories in the current server. This is a read-only operation and a useful first check of the bot's access.

For an existing installation from the original upstream repository, review any local changes before replacing it with the fork.

## Usage

You can give Hermes ordinary instructions in Discord. Specify the target server or channel if there is any ambiguity.

### Inspect a server

> List the channels and categories in this server, grouped by category. Do not make any changes.

### Preview a change

> Preview creating a text channel named community-help. Use dry run and show the planned request. Do not create the channel yet.

Every mutating action supports `dry_run: true`, which previews the planned request without contacting Discord. The preview does not verify live permissions. For channel archiving, it reports the requested prefix and destination; the final name depends on the current channel name.

### Publish a forum post

> Inspect the community forum and its available tags, then preview a post titled Community guidelines with a short starter message. Do not publish until I confirm.

The bot must read the parent channel first. Forum and media posts require starter content and may require tags; public threads in text or announcement channels have different creation rules. See the [thread creation guide](docs/reference.md#create-a-thread) for details and retry precautions.

### Compose a rich announcement

> Send a release announcement with a colored embed, a short description, fields for highlights and test results, and a link to the release notes.

The same embed format works for messages, edits, and thread or forum starter messages. When sending a message, images can also be embedded directly from uploaded files. No extra configuration is required. See the [embed reference](docs/reference.md#compose-rich-embeds).

### Configure moderation and events

> Create a disabled AutoMod rule that detects excessive mentions, blocks the message and sends a notification to the moderation channel.

> Schedule a voice event for Friday at 19:00 in the community voice channel.

See the [AutoMod guide](docs/reference.md#manage-automod) and [scheduled event guide](docs/reference.md#manage-scheduled-events). These actions use existing Discord permissions without additional enrollment.

### Audit and analyze a server

> Review this server's security and identify channels that may need attention. Do not make any changes.

> Analyze the server's channels and role distribution. Highlight channels with last activity hints older than 30 days.

Each report uses three read-only Discord REST requests, excluding transport retries. No monitoring service, additional configuration, message history downloads, or member enumeration is required. Reports explicitly identify incomplete coverage and never contain webhook tokens. See [security audit](docs/reference.md#audit-server-security) and [server analytics](docs/reference.md#analyze-server).

### Manage server structure as code

> Export the current server structure, then plan a new category and two text channels. Show me the changes before applying them.

The plugin supports JSON snapshots and targeted structural definitions. Planning is read-only. Apply requires the same definition and the returned plan ID, checks permissions and freshness, and verifies the changes. It never deletes resources automatically. See the [Server as Code guide](docs/structure.md).

### Available tools

| Tool | Scope |
| --- | --- |
| `discord_channels` | Channels, categories, threads, messages, channel permissions, and webhooks. |
| `discord_roles_members` | Server discovery, roles, members, moderation, AutoMod, scheduled events, invites, audit logs, server reports, and structural plans. |

The [tool reference](docs/reference.md) lists the actions, arguments, permissions, and limits for both tools.

### Bundled administration skill

On Hermes versions supporting plugin skills, the plugin automatically registers `discord-server-admin:administering-discord`. The agent can load it when relevant or explicitly through `skill_view`. It provides tool selection, routine execution, targeted diagnostics, and guidance for partial or uncertain operations. No separate skill installation or global prompt changes are needed.

See [the skill](skills/administering-discord/SKILL.md) and its [workflow reference](skills/administering-discord/references/workflows.md).

## Configuration

The plugin reads the existing bot token from the environment. Never include tokens in tool arguments, chat messages, or bug reports.

Channel deletion, role deletion, kicks, bans and bulk message deletion require native Hermes approval by default when invoked through the registered tools. The native Hermes gate honors the operator-selected approval mode, including explicit YOLO or approvals.mode: off. On supported interactive surfaces, Hermes presents its own approval prompt when required. Routine operations do not require this approval. An explicit destructive-action opt-in still preauthorizes that action, including low-level calls.

The following configuration keeps the preauthorization list empty, so registered destructive operations follow the native approval policy:

```yaml
discord_server_admin:
  destructive_actions: []
```

Only add an action name if you intend to allow it. Valid entries are `delete_channel`, `delete_role`, `kick_member`, `ban_member`, and `bulk_delete_messages`. Other mutating actions are not covered by this opt-in list. Elevated permission grants, privileged role assignment, and sensitive structural plans use the native gate independently. The native card includes operation-specific impact and verified resource identifiers, with safe names when available. Approval-path channel deletion checks the target first. Channel recreation can preserve explicit permission overwrites at creation time and verifies them afterward; see the [recreation guide](docs/reference.md#recreate-a-channel-without-losing-its-visibility-restrictions). Refused operations expose a structured approval outcome. See [Native approvals](docs/approvals.md).

Optionally restrict attachments to operator-controlled directories with `discord_server_admin.upload_roots`:

```yaml
discord_server_admin:
  destructive_actions: []
  upload_roots:
    - ~/discord-attachments
```

Create the directory before uploading. When the key is absent, existing attachment behavior is unchanged. An empty list disables all uploads. A configured path is resolved before use, including symbolic links; a file outside the allowed directories is rejected. Do not allow directories containing credentials or writable by untrusted processes. This is an attachment policy, not a filesystem sandbox.

### Discover servers

Ask the agent which servers the bot belongs to. Use `discord_roles_members` with `action: list_guilds` (no guild ID required), then `action: get_guild` with the selected guild ID. No native Discord toolset or extra permission enrollment is required. See the [discovery reference](docs/reference.md#discover-servers).

### Administrative scope

Restrict the plugin to selected actions, guilds, or individual channels. For example, a read-only message history tool for one channel:

```yaml
discord_server_admin:
  destructive_actions: []
  scope:
    allowed_actions:
      - list_messages
      - get_message
      - get_channel
    allowed_guild_ids:
      - "123456789012345678"
    allowed_channel_ids:
      - "234567890123456789"
```

Replace the example IDs with your own Discord snowflakes. Each allowlist is optional; omitted lists impose no additional restriction, while an empty list denies access. Lists are intersected, not combined. The plugin verifies actual resource ownership before scoped execution. See [scope policy](docs/scope.md) for conservative channel-level restrictions and interaction with native Hermes tools.

### Optional hierarchy checks

No extra permission lists or approval steps are required for routine operations. Ask the agent to inspect its role hierarchy before an administrative operation whenever useful. The `inspect_hierarchy` action is available without configuration.

To automatically check known hierarchy restrictions before supported role and member mutations, optionally set:

```yaml
discord_server_admin:
  hierarchy_preflight: true
```

The default is false, preserving the normal request flow. When enabled, the check reads live guild and member metadata and denies the operation if a known hierarchy restriction is found or the required metadata cannot be verified. It does not grant permissions or replace Discord's final checks. See the [hierarchy reference](docs/reference.md#inspect-hierarchy).

### Discover bot capabilities

Ask the agent what the bot can do in a server or channel. The read-only `inspect_capabilities` action reports permission requirements, application intent access, guild features, and relevant thread state. No configuration or manual permission list is required. Discovery is advisory: it does not hide tools or automatically block mutations.

See the [capabilities reference](docs/reference.md#inspect-capabilities).

## Security

- Grant the bot only the Discord permissions it needs. Its actual permissions and role hierarchy still determine which operations Discord accepts.
- Use dry runs before bulk changes and permission grants.
- Prefer channel archiving when deletion is unnecessary. Archiving renames the channel and can move it into an archive category; it does not delete messages.
- Message edits and thread starter text suppress mentions. Sending messages allows only explicitly listed user or role IDs, and replies do not ping their author by default.
- Treat webhook URLs returned by the tools as credentials.

See [SECURITY.md](SECURITY.md) for the threat model and vulnerability reporting, and the [tool reference](docs/reference.md#security-model) for operation-specific safeguards.

## Limits and troubleshooting

| Situation | What to check |
| --- | --- |
| Tools are missing | Confirm plugin and toolset selection, then start a new session. |
| Discord returns 403 | Check channel permissions and the bot's role hierarchy. |
| Discord returns 429 | The client retries once only for a valid delay of at most 10 seconds; longer waits are returned to the caller. The plugin also tracks exhausted buckets and global cooldowns across its own requests. Native Hermes tools and other processes do not share this state. |
| Upload rejected | Send up to 10 local files, at most 8 MiB each and 20 MiB combined. Remote URLs are not fetched. |
| Thread creation fails | Check the parent type, required tags, and the returned `retry_safe` flag before retrying. |

The plugin can manage accessible private threads but does not yet create private threads. Scheduled event creation and editing do not support cover images or recurrence rules; existing recurrence metadata is readable. Bulk ban, polls, and emoji/sticker administration are not included. The read-only permission inspection uses Discord’s computed permissions endpoints; automatic hierarchy preflight is optional and covers only supported role and member mutations. Role hierarchy and other operation-specific restrictions still apply, and dry runs cannot establish whether Discord will accept a request.

## Update

```bash
hermes plugins update discord-server-admin
```

Start a new session after updating Python tools. See [releases](https://github.com/isyuricunha/hermes-discord-server-admin/releases) for changes.

## Rich message design

The bundled [embed design guide](skills/administering-discord/references/embed-design.md) helps agents compose polished mobile-first announcements, reports and onboarding messages. It includes responsive field layouts, descriptive links, purposeful imagery, accessible status information and a pre-send review. Routine delivery ends with a confirmed API receipt; visual inspection is optional and does not require browser discovery. No new runtime formatting restrictions or dependencies.

## Development

See [live integration validation](docs/live-validation.md) for the controlled real-Discord checks and the opt-in read-only smoke test. Standard automated tests do not contact Discord.

From a checkout of this repository, in a Python virtual environment:

```bash
python -m pip install pytest
python -m pytest tests/
```

Tests mock Discord HTTP calls and require no bot token. With Hermes installed, the plugin can also be checked using its own validator:

```bash
hermes plugins validate .
```

The root contains the plugin manifest and entry point. GitHub Actions runs the test matrix before Python Semantic Release publishes a version on the fork's main branch. Contributions use Conventional Commits.

Report bugs and feature requests in [GitHub Issues](https://github.com/isyuricunha/hermes-discord-server-admin/issues). Do not include tokens, webhook URLs, or private server information.

## Credits and license

Independently maintained fork of [Ryvexam/hermes-discord-server-admin-plugin](https://github.com/Ryvexam/hermes-discord-server-admin-plugin). The original implementation and copyright belong to the upstream author.

Licensed under the [MIT License](LICENSE).
