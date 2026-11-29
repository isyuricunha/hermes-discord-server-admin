# Server as Code

[Back to README](../README.md) · [Tool reference](reference.md)

Manage the visible structure of a Discord guild through a versioned JSON definition, using the existing `discord_roles_members` tool. This feature is opt-in by use, not configuration. Nothing runs in the background.

## Workflow

1. `export_server_structure` reads guild roles and channels and returns a snapshot and SHA-256 fingerprint. Save the JSON wherever you manage your definitions.
2. `plan_server_structure` accepts the guild ID and `desired_structure`. It reads current metadata, computes a deterministic list of changes and returns a `plan_id`. Review that list. No writes occur.
3. `apply_server_structure` accepts the identical definition and plan ID. It recalculates the plan, checks existing Discord permissions and hierarchy, and verifies freshness before executing. It stops on the first failure or unconfirmed result, preserves confirmed receipts, and reads back changed resources before reporting success.

The plan ID binds the projected server state, definition and ordered steps. It is a fingerprint, not a signature, approval token or personal authorization. The agent must obtain authorization for the planned change according to its normal workflow. Sensitive registered apply calls also use the native Hermes approval gate when the actual diff sets elevated role permissions or moves an existing channel. An offline apply dry run validates input but cannot verify a live plan; use the read-only planning action for the actual diff.

## Definition

```json
{
  "version": 1,
  "roles": [
    {"key": "helper", "name": "Helper", "permissions": "0", "hoist": false}
  ],
  "channels": [
    {"key": "community", "type": 4, "name": "Community"},
    {"key": "help", "type": 0, "name": "help", "parent_key": "community"},
    {"id": "123456789012345678", "name": "announcements"}
  ]
}
```

Replace example IDs with real IDs. Optionally include `guild_id` to bind the definition to a particular guild. Existing objects require an exact ID; new objects require a globally unique symbolic key. A new name that already exists in the corresponding snapshot is rejected rather than guessed or automatically adopted. New role permissions default to zero, not the Discord default inherited from @everyone. Omitted existing resources and omitted mutable fields are untouched.

| Resource | Supported changes |
| --- | --- |
| Role | Create or update name, permission bitfield string, hoist and mentionable |
| Category | Create or rename |
| Channel | Create supported type, rename, move to a category, or remove parent |
| Parent reference | Existing category ID, new category key, or explicit null parent |

Channel types: 0 text, 2 voice, 4 category, 5 announcement, 13 stage, 15 forum, 16 media. Discord enforces feature availability. Categories cannot be nested. Existing channel type changes are not supported. New categories precede dependent channels; the returned receipts include created IDs. To reconcile again after creation, export the current structure and use those actual IDs rather than resubmitting new keys.

An unchanged exported snapshot can be planned directly. Positions, managed-role flags and channel overwrite fingerprints are read-only; modifying these fields is rejected. Existing managed roles and @everyone cannot be changed through a structural plan. Explicit role permissions must use known permission bits.

## Safety and limits

- Up to 50 changes per plan. No delete, member assignment, automatic permission-overwrite replay, or automatic rollback.
- Snapshots contain role/channel names, IDs, type, parent and position, role permission bits and flags, and overwrite fingerprints. No raw member overwrites, message content, channel topics, user profiles, webhook credentials or secrets are exported. Names and IDs can still be private; review before sharing.
- This is a targeted structural reconciliation, not a complete backup, cross-guild migration, or recreation of every Discord setting. Role colors, channel settings beyond those listed, ordering changes, per-channel overwrite editing and threads remain outside this definition.
- Optional administrative scope applies to the guild and composite action. Apply also requires all constituent action names if an action allowlist exists. Channel-only scope denies whole-guild planning. No new permission enrollment is required.
- Apply checks bot permissions and role hierarchy, then verifies the snapshot again. Existing targets are rechecked before their writes, and their channel overwrite fingerprints must remain unchanged. Discord retains final authority. The process-local transport lock prevents interleaving plugin requests within this process, not other clients.
- Discord offers no atomic transaction or conditional version check for this sequence. External changes may occur after any check; the plan fingerprint covers only exported metadata. Channel creation and moves may affect visibility. Inspect the results rather than assuming the entire server is unchanged.
- If a step fails, do not replay the old plan blindly. Inspect the failed resource, export again, replace completed new keys with their actual IDs, and plan only the remaining changes. Confirmed receipts are returned even if final verification fails. No automatic rollback or deletion is attempted.

See [Discord guild resources](https://docs.discord.com/developers/resources/guild), [channel resources](https://docs.discord.com/developers/resources/channel), and [permissions](https://docs.discord.com/developers/topics/permissions).
