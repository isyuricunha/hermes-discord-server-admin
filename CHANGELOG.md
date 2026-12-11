# Changelog

<!-- version list -->

## v1.10.0 (2026-12-11)

### Bug Fixes

- Resolve media in forwarded Discord messages and Components V2
  ([`290cf81`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/290cf8171f93b844140f458f1603382f57b33fed))

### Continuous Integration

- Upgrade GitHub Actions to Node.js 24 runtimes
  ([`b2275f9`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/b2275f9f3fe0432611fb435634ce2b07fe9eeadd))

### Documentation

- Describe plugin purpose and practical use cases
  ([`61970ee`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/61970ee6186fd9c3ae96d03fe066d1cc188a0227))

### Features

- Expose Discord message media and exact message reads
  ([`99c21af`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/99c21af29d071bb9bc15dbef1b77a6b93e111d29))


## v1.9.0 (2026-11-30)

### Features

- **guilds**: Discover Discord servers without native tools
  ([`b431ad7`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/b431ad758c67ee6942957ecbe89997ad0b31fb36))


## v1.8.0 (2026-11-29)

### Documentation

- **embeds**: Keep delivery verification proportional
  ([`2400cc2`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/2400cc2e30e18fc350a4feec283c243ecd7793bb))

### Features

- **embeds**: Guide agents toward polished mobile-first messages
  ([`8ebcbf7`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/8ebcbf758e525afad04034fda18760c1e648a5d3))


## v1.7.0 (2026-11-29)

### Bug Fixes

- **approval**: Follow canonical Hermes approval decisions
  ([`e836f64`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/e836f641581e317fa6bf313a45ca74efb7da799b))

- **approval**: Log sanitized native gate failure categories
  ([`202dde7`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/202dde7100acf896bff95c46c58b5f8bdb7ba81b))

### Features

- **approval**: Explain Discord targets impacts and refusal outcomes
  ([`5120f92`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/5120f9222669af90ff32a7682f8620418983b79e))

- **approval**: Request native consent for sensitive Discord operations
  ([`719fda2`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/719fda2b4b850a03bc048f9d7951f026f5d7f28c))

- **channels**: Preserve explicit permissions during recreation
  ([`9cb1d49`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/9cb1d4947a981216ff7270b733ccdb3aa0f5ff38))


## v1.6.0 (2026-11-29)

### Bug Fixes

- **admin**: Verify moderation receipts and synchronize guidance
  ([`9798126`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/9798126a22bf28e08f6d616fc0aca078ace2f04c))

- **messages**: Report unconfirmed edits with recovery identifiers
  ([`84678d6`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/84678d62e4719c6d6ed0570d645a16b75f7d0f1a))

- **reporting**: Distinguish inconsistent permission data and document coverage
  ([`5124b5f`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/5124b5fa6f5111fe578970ba15458f2d2f979865))

- **structure**: Recheck targets and document reconciliation boundaries
  ([`a85fa95`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/a85fa95d1b84219d81b78b873bf04fc961b6f9f8))

### Features

- **automod**: Administer native Discord moderation rules
  ([`51fc899`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/51fc899a59df1070fc7c0cc63573c2c1e9610e85))

- **events**: Manage scheduled Discord events
  ([`b499ff2`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/b499ff2aada10993cdea15dc935f528a24cf00fc))

- **moderation**: Add ban management reactions and selective cleanup
  ([`e038908`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/e0389084df3af2a84eddc281f63c23f41adb8c7f))

- **reporting**: Audit server security and aggregate activity
  ([`1ef2bca`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/1ef2bca78ef54be874aed262c5b0e608d4ad2d3e))

- **structure**: Export plan and reconcile Discord server structure
  ([`03c7ff0`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/03c7ff085995a8a3add381d6447392be1f9d5860))

### Testing

- **integration**: Document live Discord validation and add readonly smoke test
  ([`6b611f7`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/6b611f72774ca7af8c7edfaa0717158858b9d849))


## v1.5.0 (2026-11-29)

### Features

- **discovery**: Inspect bot capabilities and application intents
  ([`77c8705`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/77c87051be7d4b7222a912b126588eea21f5efbd))

- **forums**: Manage forum settings and tags
  ([`71bd7d4`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/71bd7d49022920c7c7c345c5778268439d44e50f))

- **http**: Coordinate Discord bucket and global cooldowns
  ([`59036dd`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/59036dd6bc4c69209abf8d1857b9648e8469bfbe))

- **messages**: Support rich Discord embeds
  ([`6717b3c`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/6717b3c3f063db8de68ecd8c159191ef14ff0ae0))

- **messages**: Upload multiple attachments and embed local images
  ([`5b798fc`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/5b798fcddcab3b663f835c7f0cdc00b911b2020f))

- **permissions**: Inspect Discord-computed member and role permissions
  ([`cceb659`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/cceb6595bfab487ed0475cab6414ae96f3c8e7a4))

- **roles**: Inspect hierarchy and optionally preflight mutations
  ([`329ac33`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/329ac3347ce6cec437f310e8c463609afdbf09f6))

- **security**: Enforce administrative resource scopes
  ([`f01788f`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/f01788f16e2952827ed2abc92290b77fa107174b))

- **skills**: Bundle Discord administration guidance
  ([`ae3abe1`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/ae3abe1623f47d5d416aef8c116975bfddabcd61))

- **threads**: Manage lifecycle and membership
  ([`3b160bb`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/3b160bbde5cc18a48b057688e9e4851161271de6))


## v1.4.0 (2026-11-29)

### Bug Fixes

- **channels**: Preserve the larger stage-channel capacity
  ([`63cb5ae`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/63cb5ae7583e2b3b15b1d852e4b4d28dcc472806))

- **channels**: Preview archive operations without HTTP requests
  ([`c745243`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/c745243704f5e036a9e69de0700cac5c1b6b28b3))

- **http**: Identify the client using Discord user-agent format
  ([`f3ff7d7`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/f3ff7d7b72f0dfa0fe45777e11b53938f4ccc0e0))

- **http**: Respect retry-after without premature requests
  ([`6c04864`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/6c04864e03dd0ba6452eea1a4d3f85bf3fff8338))

- **messages**: Report unconfirmed writes instead of false success
  ([`79c73cd`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/79c73cd0748fcb15b4c98d3e425f1a7209ba7358))

- **messages**: Suppress accidental pings on edits and replies
  ([`81affa9`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/81affa97b11187161dfe98b57f13f54529b199bd))

- **messages**: Validate explicit mention allowlists
  ([`edf5e40`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/edf5e4015c533d4022e323137502c0ec536fe649))

- **ordering**: Validate bulk position entries before submission
  ([`7eed8d6`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/7eed8d63e76d92c43c54aab71eb2362917ad035a))

- **permissions**: Reject invalid grants and support explicit clearing
  ([`c536c79`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/c536c79e44fccf91559ecc12a8615b0e31ff4347))

- **roles**: Reject invalid colors instead of silently ignoring them
  ([`693ad53`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/693ad534c1c702a7b1d2b34fd640386acd9ce08a))

- **security**: Distinguish local validation from external exceptions
  ([`fb7a9b6`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/fb7a9b603df090cfe52acea47582beeb24799ded))

- **security**: Refuse authenticated HTTP redirects
  ([`ca7e0bf`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/ca7e0bf0a71f5930785f2b48933a81b59980019e))

- **security**: Reject malformed Discord resource identifiers
  ([`6ebb75f`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/6ebb75f2b58c3bcdbc6c5d9e08cf001b51ef2de4))

- **security**: Return safe Discord error diagnostics
  ([`c53d20a`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/c53d20adac565582a7b9abc9168e2bcbe010e0e1))

- **uploads**: Bound file reads and protect multipart headers
  ([`4033b02`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/4033b023da8f8629e0bf130501c3002d738be05e))

- **validation**: Enforce Discord numeric and boolean bounds
  ([`4c9828d`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/4c9828db68639b9ed729329f7c0761e15b276221))

- **validation**: Preserve message formatting and reject invalid text fields
  ([`2cc1af1`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/2cc1af1604be900c28ee6839f37d178915674b06))

- **validation**: Reject null resource IDs except category removal
  ([`e17e1bf`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/e17e1bfb03ac9e497b4cd7b95cfe4134caa0adb6))

- **validation**: Require boolean dry-run values
  ([`f5a476b`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/f5a476b90ecf8a2641965f86fc4bfc4743058550))

### Code Style

- **tests**: Normalize trailing newline
  ([`772d174`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/772d17434bd0f830e1733c1fad4d7b0281ada26e))

### Documentation

- Synchronize Discord contracts and security guidance
  ([`bab5614`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/bab561422e5bf2cf6f118eb32238496836f0ff25))

- **readme**: Improve onboarding and separate tool reference
  ([`a773a75`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/a773a75afdfa6712661a3aba0137594ab0084139))

### Features

- **audit**: Send reasons for role and member mutations
  ([`da9e5ed`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/da9e5edde21e040cd453a43afbe53e406a7f08f2))

- **members**: Support clearing nicknames explicitly
  ([`3c09988`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/3c09988339daf4b2c247a4311c32db90843e074f))

- **messages**: Expose author IDs and edit timestamps
  ([`deedf1e`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/deedf1ec25f73b54732d99f7235af4cf6bd2285c))

- **messages**: Support bounded history pagination
  ([`6c62a98`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/6c62a98f55a31b78ca3aa9f50cd5320e9379e086))

- **messages**: Support Discord nonce deduplication
  ([`421d8dc`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/421d8dc4c2fc4fb970e79e2906270258d45db8db))

- **permissions**: Recognize thread and moderation permission names
  ([`1b96a6c`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/1b96a6c7bb14bb083135b96eb8fcf4fce91052f3))

- **security**: Allow operators to restrict attachment directories
  ([`bb08fac`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/bb08fac8c814ab67d7f1856b17c62e798e435246))

- **threads**: Configure inactivity and slowmode on creation
  ([`5bcf6c6`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/5bcf6c61d1920f41bfb292b2a7bc7221ff068c8c))

### Testing

- **dry-run**: Cover every mutating action without network access
  ([`02a01a9`](https://github.com/isyuricunha/hermes-discord-server-admin/commit/02a01a9d5e420b3599ea6284ebe18e4bb0fdd14c))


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
