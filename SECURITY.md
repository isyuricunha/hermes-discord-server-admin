# Security Policy

## Scope

This plugin only ever talks to `https://discord.com/api/v10`. It does
not patch, monkeypatch, or otherwise modify any Hermes core file.

## Threat model

The primary risk surface is a `discord_channels`/`discord_roles_members`
tool call whose arguments are influenced by agent/LLM output — which
may itself be influenced by untrusted content the agent read (classic
prompt-injection surface). This plugin defends against:

- **Credential exfiltration/override.** The bot token is read only
  from `DISCORD_BOT_TOKEN` (env). No code path accepts a token from a
  tool call.
- **Irreversible actions triggered by a manipulated agent.**
  `delete_channel`, `delete_role`, `kick_member`, and `ban_member` are
  deny-by-default. They only execute when explicitly named in
  `discord_server_admin.destructive_actions` in `config.yaml` — an
  operator-controlled file, not something a tool call can edit. Until
  that opt-in is set, these four actions only ever return an error (or
  a `dry_run` preview), regardless of what the calling agent requests.
- **Unreviewable bulk permission grants.** Named permissions
  (`allow`/`deny`/`permissions`) are resolved through a fixed
  name→bit map. A raw integer bitfield is still accepted
  (`raw_permissions`/`raw_allow`/`raw_deny`) for flexibility, but is
  logged at INFO level distinctly from named grants, so a reviewer
  scanning logs can spot when one was used.
- **Blind execution of a destructive or bulk change.** Every mutating
  action accepts `dry_run: true`, returning the exact method/path/body
  that would be sent without making the call — lets an agent (or the
  operator watching the transcript) preview before committing.

## What this plugin does NOT protect against

- A malicious/compromised Hermes core or a malicious co-installed
  plugin with equal or greater privilege.
- The bot's own Discord role hierarchy and permissions — Discord
  itself enforces that the bot's role must sit above any role it
  manages, and that the bot actually holds the permission it's trying
  to exercise. This plugin does not pre-check that; a 403 comes back
  from Discord and is enriched with a hint, not prevented locally.
- Operator error: if you add `delete_channel` (or the other three) to
  `destructive_actions`, an agent that calls that action *will*
  execute it for real, subject only to Discord's own permission
  system. That opt-in is a deliberate trust decision, not a suggestion.

## Reporting a vulnerability

Open an issue at
https://github.com/Ryvexam/hermes-discord-server-admin-plugin/issues,
or for anything you'd rather not post publicly, contact the maintainer
directly (see the GitHub profile).
