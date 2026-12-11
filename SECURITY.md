# Security Policy

## Scope

This plugin only ever talks to `https://discord.com/api/v10`. It does
not patch, monkeypatch, or otherwise modify any Hermes core file.

## Threat model

The primary risk surface is a `discord_channels`/`discord_roles_members`
tool call whose arguments are influenced by agent/LLM output. which
may itself be influenced by untrusted content the agent read (classic
prompt-injection surface). This plugin defends against:

- **Credential exfiltration/override.** The bot token is read only
  from `DISCORD_BOT_TOKEN` (env). No code path accepts a token from a
  tool call.
- **Irreversible actions triggered by a manipulated agent.**
  `delete_channel`, `delete_role`, `kick_member`, `ban_member`, and `bulk_delete_messages` are
  deny-by-default. Registered tools require native Hermes approval unless explicitly
  preauthorized in `discord_server_admin.destructive_actions` in `config.yaml`.
  Direct low-level calls retain the original explicit opt-in guard. Offline previews
  never execute the action.
- **Unreviewable bulk permission grants.** Named permissions
  (`allow`/`deny`/`permissions`) are resolved through a fixed
  name-to-bit map. Explicit raw integer bitfields remain supported
  (`raw_permissions`/`raw_allow`/`raw_deny`) and are logged distinctly.
  The registered tools request native approval for elevated grants.
- **Blind execution of a destructive or bulk change.** Every mutating
  action accepts `dry_run: true` for an offline preview. Single-request
  previews report the method, path and body; structural apply previews
  identify the composite plan. Archive previews report the prefix and
  destination because the current name is read during execution.

## Administrative scope

Operators can restrict the two plugin tools using action, guild and channel allowlists. Discord resource ownership is checked before scoped operations, including indirect webhook and invite targets. A malformed scope or a raised configuration-loading error denies the request. Offline previews never substitute for verification at execution time.

Channel-level scopes deliberately deny guild-wide operations, category mutations, channel deletion, permission-overwrite mutations, channel reordering, thread creation, parent-wide archive listings, and forum settings and tag mutations, since these can affect other resources. See [the scope policy](docs/scope.md) for the exact contract.

This is a plugin-level restriction, not a global Discord or Hermes sandbox. Native tools, other plugins, direct API clients and previously issued credentials are outside its enforcement boundary. Configure those separately. Resource ownership is verified before execution, not atomically with the Discord mutation; concurrent changes in Discord can affect the result.

## Advisory capability discovery

Capability reports expose selected permission and application intent metadata, not raw application objects, owner information or credentials. Missing or inaccessible metadata is not interpreted as a confirmed denial. Reports respect administrative scope and do not change tool registration, permissions or authorization rules.

## Moderation and events

AutoMod rules are disabled by default on creation unless explicitly enabled. Alert actions may send member content to the selected moderation channel; configure visibility appropriately. Rule and event deletion remain direct Discord-authorized actions, not part of the destructive-action opt-in. Bulk message deletion requires native approval or explicit preauthorization, and explicitly selected recent message IDs. A successful bulk request does not prove that every supplied message existed. Inspect uncertain writes before retrying.

## Read-only server reports

Security audit and analytics respect guild/action scope and are denied with channel-only scope. Reports use three bounded REST reads (excluding retries), no individual member enumeration or message history reads, and return only selected aggregate fields, resource IDs and fixed recommendations. Raw webhook URLs, tokens and creator details are never returned by the audit. Findings do not authorize automatic remediation, and missing visibility or metadata is not evidence of safety. Reports do not establish individual member permissions or prove inactivity.

## Structural plans

Structural export and planning are read-only and scoped to a guild. Apply verifies the current projected state and the exact definition against the plan fingerprint, enforces constituent action allowlists, checks Discord permissions and hierarchy, and verifies receipts. The fingerprint is not authorization. Structural plans never delete resources or replay member-specific overwrites. Managed roles and @everyone are protected from modification. Existing channel overwrite fingerprints are verified after changes. No atomicity or rollback is promised; external clients may change state between checks. Names and IDs in snapshots can be sensitive. See [structural planning](docs/structure.md).

## Channel recreation

Explicit creation-time permission overwrites are validated and sent in the same creation request, not applied after a temporarily unrestricted channel is created. Exact overwrite readback, target guild/type and requested parent are checked. An unconfirmed result retains the created ID when known and forbids blind retries. A configured action allowlist must also permit set_channel_permission; elevated explicit grants follow native approval policy. Point-in-time recreation definitions can contain private names, topics and member IDs and should be handled as sensitive metadata. Missing overwrite data never implies an empty list. Recreation is not a full backup or an effective-permission guarantee.

## Native approval boundary

Registered tools escalate sensitive operations through the host's approval gate at the handler boundary. The plugin binds the rule key to exact arguments and role permission evidence, rechecks scope after approval, and never accepts model-supplied approval flags. Explicit host policy is evaluated by the native gate, including YOLO and approvals.mode: off. Without explicit host authorization, unavailable interactive contexts remain blocked. Scope, validation and Discord permissions still apply. See [native approvals](docs/approvals.md) for the supported operations and compatibility boundary.

## Additional safeguards

The HTTP client refuses authenticated redirects and avoids exposing raw API error bodies. Discord IDs and operation inputs are checked before HTTP requests. Attachment reads are bounded per file and per request, and operators can restrict attachments with `discord_server_admin.upload_roots`. The default attachment behavior remains unrestricted for compatibility.

## What this plugin does NOT protect against

- A malicious/compromised Hermes core or a malicious co-installed
  plugin with equal or greater privilege.
- A local process able to change allowed directories concurrently. The optional attachment restriction is not a filesystem sandbox. Keep credentials outside allowed directories.
- The bot's own Discord role hierarchy and permissions. Discord remains
  authoritative. Read-only hierarchy inspection and optional preflight
  detect known blockers; they cannot guarantee that a mutation will
  succeed. Preflight is disabled by default, and live permissions or
  role positions can change between requests.
- Operator error: if you add `delete_channel` (or another gated action) to
  `destructive_actions`, an agent that calls that action *will*
  execute it without a native approval prompt, subject to the plugin's
  existing validation and scope checks and Discord's permission system.
  That opt-in is a deliberate trust decision, not a suggestion.

## Reporting a vulnerability

Open an issue at
https://github.com/isyuricunha/hermes-discord-server-admin/issues,
or for anything you'd rather not post publicly, contact the maintainer
directly (see the GitHub profile).

### Reading message media and profile credentials

Message reads expose selected attachment, embed, component and forwarded snapshot metadata, including signed media URLs. Component traversal is bounded by depth, item and snapshot counts; an incomplete projection carries an explicit warning. Component media inspection URLs are restricted to Discord CDN hosts. A forwarded message is not authorization to fetch or mutate the original message. These URLs and message contents are untrusted and may reveal private media; do not publish them or follow arbitrary embed links. The plugin does not fetch attachment bytes. Hermes native vision can inspect the relevant Discord CDN image when requested. Credentials are resolved via Hermes profile-aware secret scope when present. Missing or unscoped credentials never fall back to another profile’s process token. Older single-profile Hermes installations without that module retain the legacy environment lookup. Never inspect process environments to recover a bot token.
