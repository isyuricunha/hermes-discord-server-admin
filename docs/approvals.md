# Native approvals

[Back to README](../README.md) · [Tool reference](reference.md)

The registered Discord administration tools use the same Hermes tool-approval gate as dangerous terminal actions. No separate messaging bot, approval server, or plugin permission enrollment is required. Hermes selects the approval surface, such as Telegram or a compatible CLI.

## When approval is required

- Deleting a channel or role, kicking or banning a member, and bulk-deleting selected messages, unless the action is explicitly preauthorized by the existing destructive_actions setting.
- Creating or updating a role or setting a channel overwrite with elevated permission bits, including administrator, server/role/channel/webhook management and member moderation. Unknown permission bits are also treated as sensitive.
- Assigning a role that currently has these elevated permissions.
- Applying a structural plan that actually sets elevated role permissions or moves an existing channel to a different parent.

Routine reads, ordinary messages, regular channel creation and offline dry runs do not prompt. Channel/category creation with explicit elevated permission grants uses the native gate. Registered deletion requiring approval verifies the channel before calling the gate; a 403 or 404 reports an inaccessible or unconfirmed target, without requesting approval or sending a deletion. Role assignment inspects the target role before dispatch. Structural plans only perform an additional read-only diff when their definition might contain sensitive changes; unchanged exported metadata alone does not trigger approval.

The approval summary uses neutral action labels, resource IDs, and operation-specific impact statements. For an interactive request, the plugin attempts read-only metadata lookup for the exact channel or role and includes a safe name when available. Names containing markup, links, controls or other unsupported characters are omitted; the ID is authoritative. The summary does not include message content, topics, tokens, personal identities or arbitrary reasons. Explicit host bypass does not trigger extra display-only reads. Channel deletion on the native approval path still performs its target verification and captures a point-in-time recreation definition. Review the target and any planned diff before accepting. The rule key is a SHA-256 fingerprint of the exact tool, arguments and relevant permission evidence. Session and permanent approval choices are managed by Hermes and do not approve unrelated targets or modified payloads.

## Policy and compatibility

The registered handler calls the native tools.approval.request_tool_approval gate after static validation, scope checks and an offline mutation preview. This avoids treating a pre_tool_call directive as a trusted grant after other hooks may rewrite arguments. Approval is not a new model-visible tool parameter. The adapter currently depends on internal Hermes approval functions, including the _presence helper. The public pre-tool hook does not expose a verified approval receipt to the registered handler. The Hermes plugin validator reports a private-core-import compatibility warning for this adapter; this is a deliberate, documented compatibility boundary, not a public stable ABI. Support is checked at runtime and unavailable or incompatible hosts fail closed for approval-required operations. The existing destructive_actions opt-in remains available on older hosts and in noninteractive automation for the five preauthorized actions.

The canonical Hermes gate decides according to the operator-selected policy, including explicit process/session YOLO and approvals.mode: off. Without explicit host bypass, an unavailable interactive surface blocks the operation. A denied decision, malformed response, or failed gate always blocks it. Unattended auto-approval settings alone do not count as explicit host bypass. The plugin does not change Hermes approval settings. Direct low-level handler calls retain the original destructive-action guard; they are not a substitute for the registered agent tools or their elevated-permission policy.

After approval, the plugin checks credentials and scope again, and rechecks elevated role-assignment permissions. Structural apply continues to check its plan fingerprint, hierarchy and write receipts. These checks cannot make Discord mutations atomic, and they do not replace Discord's permissions. Other direct API clients, native tools and unrelated plugin tools have their own policies. This policy does not classify every possible change in server visibility.

Refused requests return approval_outcome, executed: false and retry_safe: false. The outcome distinguishes explicit denial, timeout, failed delivery, cancellation, unavailable interactive context, invalid responses and adapter errors. Unknown host outcomes map to unavailable; the plugin never guesses from free-text errors or repeats private refusal reasons. If the user denies a request or does not respond, do not retry through another tool or change configuration to bypass the decision. Preview or inspect instead. The standard card header and synthetic tool label are owned by Hermes; the plugin customizes the reason/impact section only.

See [Hermes event hooks](https://hermes-agent.nousresearch.com/docs/user-guide/features/hooks) and [Hermes approval implementation](https://github.com/NousResearch/hermes-agent/blob/main/tools/approval.py).

If a native approval fails before a card is displayed, inspect the host log for the fixed "Discord approval blocked" diagnostic. It distinguishes missing interactive context, gate outcome and adapter exception stage without logging arguments, credentials or session identifiers. Never modify preauthorization to work around a refused request.
