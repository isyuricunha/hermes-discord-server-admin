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
  deny-by-default. They only execute when explicitly named in
  `discord_server_admin.destructive_actions` in `config.yaml`. an
  operator-controlled file, not something a tool call can edit. Until
  that opt-in is set, these five actions only ever return an error (or
  a `dry_run` preview), regardless of what the calling agent requests.
- **Unreviewable bulk permission grants.** Named permissions
  (`allow`/`deny`/`permissions`) are resolved through a fixed
  name→bit map. A raw integer bitfield is still accepted
  (`raw_permissions`/`raw_allow`/`raw_deny`) for flexibility, but is
  logged at INFO level distinctly from named grants, so a reviewer
  scanning logs can spot when one was used.
- **Blind execution of a destructive or bulk change.** Every mutating
  action accepts `dry_run: true` to preview the planned method, path and body without an HTTP request. Archive previews report the prefix and destination because the existing channel name must be read during execution.

## Administrative scope

Operators can restrict the two plugin tools using action, guild and channel allowlists. Discord resource ownership is checked before scoped operations, including indirect webhook and invite targets. A malformed scope or a raised configuration-loading error denies the request. Offline previews never substitute for verification at execution time.

Channel-level scopes deliberately deny guild-wide operations, category mutations, channel deletion, permission-overwrite mutations, channel reordering, thread creation, parent-wide archive listings, and forum settings and tag mutations, since these can affect other resources. See [the scope policy](docs/scope.md) for the exact contract.

This is a plugin-level restriction, not a global Discord or Hermes sandbox. Native tools, other plugins, direct API clients and previously issued credentials are outside its enforcement boundary. Configure those separately. Resource ownership is verified before execution, not atomically with the Discord mutation; concurrent changes in Discord can affect the result.

## Advisory capability discovery

Capability reports expose selected permission and application intent metadata, not raw application objects, owner information or credentials. Missing or inaccessible metadata is not interpreted as a confirmed denial. Reports respect administrative scope and do not change tool registration, permissions or authorization rules.

## Moderation and events

AutoMod rules are disabled by default on creation unless explicitly enabled. Alert actions may send member content to the selected moderation channel; configure visibility appropriately. Rule and event deletion remain direct Discord-authorized actions, not part of the destructive-action opt-in. Bulk message deletion requires its own existing-style opt-in and explicitly selected recent message IDs. A successful bulk request does not prove that every supplied message existed. Inspect uncertain writes before retrying.

## Read-only server reports

Security audit and analytics respect guild/action scope and are denied with channel-only scope. Reports use three bounded REST reads (excluding retries), no individual member enumeration or message history reads, and return only selected aggregate fields, resource IDs and fixed recommendations. Raw webhook URLs, tokens and creator details are never returned by the audit. Findings do not authorize automatic remediation, and missing visibility or metadata is not evidence of safety. Reports do not establish individual member permissions or prove inactivity.

## Structural plans

Structural export and planning are read-only and scoped to a guild. Apply verifies the current projected state and the exact definition against the plan fingerprint, enforces constituent action allowlists, checks Discord permissions and hierarchy, and verifies receipts. The fingerprint is not authorization. Structural plans never delete resources or replay member-specific overwrites. Managed roles and @everyone are protected from modification. Existing channel overwrite fingerprints are verified after changes. No atomicity or rollback is promised; external clients may change state between checks. Names and IDs in snapshots can be sensitive. See [structural planning](docs/structure.md).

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
  execute it for real, subject only to Discord's own permission
  system. That opt-in is a deliberate trust decision, not a suggestion.

## Reporting a vulnerability

Open an issue at
https://github.com/isyuricunha/hermes-discord-server-admin/issues,
or for anything you'd rather not post publicly, contact the maintainer
directly (see the GitHub profile).
