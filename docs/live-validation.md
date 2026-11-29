# Live integration validation

[Back to README](../README.md)

A release-candidate integration audit exercised the plugin with a real bot and an explicitly authorized Discord guild. The installed gateway and its configuration were left unchanged. Results below omit guild, user, resource and credential identifiers.

## Observed results

| Check | Result |
| --- | --- |
| Read-only handler calls | 10/10 |
| Initial isolated lifecycle handler calls | 33/33 |
| Follow-up attachment diagnostic calls | 5/5 |
| Final focused lifecycle handler calls | 10/10 |
| Final reproducible read-only smoke test | 10/10 |
| Separate stale plan rejection | Confirmed |
| Temporary guild resources removed | 12/12 |
| Preexisting collection IDs retained | Confirmed |

The initial lifecycle run covered structural creation and updates, hierarchy, attachments and embeds, reactions, message history, threads and membership, forum tags and posts, disabled AutoMod rules, and scheduled external events. The temporary category was created with a default-role view denial, and child visibility was checked before posting. All other write operations targeted resources created for the test. Cleanup checked the resulting guild collections and verified that created channels and threads were no longer accessible (404).

The initial attachment readback expected two ordinary attachments and did not pass. A valid generated PNG and subsequent focused checks confirmed that Discord can represent an uploaded image used in an embed only in the embed image. The final readback checked the actual attachment filenames and embedded image URL, rather than counting all uploaded files solely through the ordinary attachments array.

The focused lifecycle run also verified that embed-only editing preserved message content, that bulk deletion removed the explicitly selected disposable messages, and that a stale plan was rejected without changing the target. The bulk-delete opt-in was enabled only in the isolated test process. No live member bans, kicks, timeouts, or modifications to existing rules and events were performed.

## Reproduce the read-only smoke test

Run from the repository using the Hermes Python environment, with DISCORD_BOT_TOKEN supplied through your usual secure environment mechanism. Use only a guild that you are authorized to inspect:

```sh
python tests/live_smoke.py --guild-id YOUR_AUTHORIZED_GUILD_ID
```

This command is not part of default pytest discovery or CI. It refuses non-GET requests and prints status, elapsed time and error codes only, without dumping response objects. Existing operator scope and Discord permissions still apply. A failed or incomplete check is not proof of a plugin defect: the bot may lack access or Discord may be unavailable.

For write verification use a dedicated test guild or temporary restricted resources, keep a ledger of created IDs, verify each mutation by readback and remove only the resources created for the test. Never run destructive tests on existing members, channels, messages or other resources. The full lifecycle audit above was a separate controlled integration run, not an automatic write-test command.

These observations validate the exercised paths, not every possible Discord permission combination, channel type, race or rate-limit condition. Automated regression tests still use mocked HTTP responses. No visual client-rendering or long-duration throughput benchmark was performed.

## Channel recreation and unavailable-target validation

A later controlled integration run verified a real HTTP 404 for a previously deleted channel through the registered deletion handler. The handler returned not_requested without invoking approval or sending DELETE. Two new restricted text channels were then created using explicit role/member overwrites and the supported recreation definition returned by get_channel. Independent REST reads confirmed matching overwrite sets, topic and slowmode. Both disposable channels were removed; the original channel collection IDs were preserved. No existing resources or members were modified.

This confirms the exercised creation/recreation path, not full restoration of channel history, all settings or effective access under changing guild membership.
