
# Administrative scope

[Back to README](../README.md)

Scope limits the actions and resources accessible through `discord_channels` and `discord_roles_members`. It supplements Discord's own permission checks and the existing destructive-action opt-in. It never grants a permission Discord has denied.

## Configuration

Add an optional `scope` object to the operator-controlled `discord_server_admin` section in Hermes' profile configuration.

| Field | Meaning |
| --- | --- |
| `allowed_actions` | List of exact action names from the [tool reference](reference.md). |
| `allowed_guild_ids` | List of allowed guild snowflake strings. |
| `allowed_channel_ids` | List of allowed channel or thread snowflake strings. |

Omit a field for no additional restriction. An empty list denies access. Multiple lists intersect. Invalid types, unknown scope fields and unknown action names deny requests. An absent scope preserves previous behavior.

Example: restrict message sending and history reads to one channel.

```yaml
discord_server_admin:
  scope:
    allowed_actions:
      - send_message
      - list_messages
      - get_message
    allowed_guild_ids:
      - "123456789012345678"
    allowed_channel_ids:
      - "234567890123456789"
```

All IDs are examples. Use your own IDs, quoted as strings.

## Guild and channel boundaries

Guild-scoped actions use the guild in their REST path. Channel-scoped actions verify channel identity and guild ownership with Discord. Webhook deletion and invite revocation first resolve the corresponding resource to its actual channel; caller-supplied guild or channel claims are not trusted. Channel moves verify the destination is an authorized category in the same guild.

When a channel allowlist is present, IDs are matched exactly. Listing guild-wide resources, parent-wide archived threads, forum settings and tag mutations (including post tags), guild-wide mutations, creating channels or threads, deleting channels, changing permission overwrites, changing channel positions, and mutating categories are denied. These operations can affect other channels or create resources not in the allowlist. Use a guild-level scope plus an appropriate action allowlist when you need these operations. A thread is a distinct channel and needs its own ID in a channel allowlist.

The guild/channel scope applies to reads and writes, including calls with a misleading `dry_run` value on read actions. Action allowlists also apply to previews.

## Server discovery

`list_guilds` needs no guild ID. If a guild allowlist is present, only matching servers are returned; excluded IDs and counts are never exposed. An empty resource allowlist denies discovery, as does any channel allowlist. Discovery respects the action allowlist. Under a guild allowlist, raw pagination cursors are not exposed or accepted. `get_guild` follows normal guild-wide scope rules.

## Offline previews

Mutating actions still support offline `dry_run: true`. Static restrictions are checked immediately. A preview with unresolved ownership includes `scope_verified: false` and is not an authorization decision. The plugin performs the required checks at execution time.

## Composite structural plans

Server structure export, planning and apply are guild-wide actions and are denied when a channel allowlist is configured. When an action allowlist exists, applying a plan also requires permission for each constituent create/update action. A plan is not approval to bypass any policy. See [Server as Code](structure.md).

## Enforcement boundary

- The two plugin tools enforce these restrictions on every call. Hermes native Discord tools and other API clients do not inherit them. Restrict native toolsets or configure `discord.server_actions` separately.
- Scope does not establish the caller's personal Discord identity or replace Hermes session admission and approval policies.
- Resource verification uses authenticated read requests, so the bot needs access to the target and relevant metadata. Lookup failures deny execution. There is no cross-request atomic transaction with Discord.
- Existing destructive-action opt-ins remain necessary. Webhook creation can issue a credential capable of actions outside the plugin; restrict that action if needed.

For API contracts see Discord's [channel](https://docs.discord.com/developers/resources/channel), [guild](https://docs.discord.com/developers/resources/guild), [webhook](https://docs.discord.com/developers/resources/webhook) and [invite](https://docs.discord.com/developers/resources/invite) documentation.
