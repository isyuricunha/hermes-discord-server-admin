# Design polished Discord embeds

Use this reference for new or redesigned rich messages. These are editorial guidelines, not additional API restrictions or mandatory approvals. Adapt to the user's content, language, brand and audience.

## Composition workflow

1. Decide the purpose and what readers should know or do first. Choose a release, announcement, event, onboarding, moderation, status or report layout.
2. Select accurate essential facts. Lead with an outcome, not generic hype, filler or a repeated title. Place the main call to action near the top or in a clearly labeled links field.
3. Compose the reading order: focused headline, brief lead, meaningful facts, action, optional useful visual and optional attribution/time.
4. Use the user's real visual identity. Keep recurring posts consistent, but never impose a single template on every message. Status colors supplement explicit status text. Do not invent a palette, logo, link, version or claim.
5. Inspect the payload as a reader before sending. Verify the destination and content against the request. Do not post duplicates just to compare layouts.

## Mobile-first layout

- Start with one focused embed. A headline of roughly 35–75 characters, one to three useful sentences and two to five fields are sensible starting points, not hard limits. Preserve required technical, legal, setup or safety details. Put extensive background in a linked resource or a separate logical section if needed.
- Group related information. Use consecutive `inline: true` fields for compact facts such as version, access, status, date or test count. Two or three short fields often work well; clients can stack them, so each must remain understandable on its own. Use full-width fields for longer content and link groups.
- Prefer clear labels and restrained emphasis. Avoid needless line breaks, separate fields for every link, walls of text, excessive emojis, repetitive headings, decorative separators, invisible spacer fields and ASCII tables.
- Use `image` for relevant cover art, screenshots, diagrams or charts when it adds value. Reserve `thumbnail` for a small recognizable logo/avatar. Avoid using the same artwork twice or cramming a detailed cover beside the text. Do not invent or fetch random images to fill a gap. If a suitable authorized image is unavailable, omit it.
- Keep crucial facts as text, not only inside an image. The supported embed schema does not provide image alt text. Never rely on color alone for status.
- Discord determines wrapping, theme, spacing and image size. Do not promise fixed columns, CSS, custom fonts or exact mobile rendering. Buttons/components are not part of the plugin's current writable embed schema. Use only supported fields.

## Links and media

Use the title's `url` for a verified primary destination when useful. In `description` or `fields[].value`, use concise descriptive Markdown links, e.g. `[Download](https://example.org/download)`. Keep field names, titles and footers plain. A URL property takes a raw HTTP(S) URL, not Markdown.

Group secondary links in one full-width field with line breaks, most important first. Avoid duplicated destinations, labels that look like URLs, long tracking URLs, nested Markdown or a separate field for each link. If a masked Discord invite or other link renders literally in the target client, use a short plain URL instead, preserving its destination. Do not claim that every masked link renders identically across clients.

Only use verified destinations and authorized images. For local images intended for upload, use `attachment://filename` matching the actual basename. No credentials, private URLs, unrelated files or unrequested mentions. Use native mention allowlists only when a ping is intended.

## Example patterns

These JSON examples contain fictional project data and placeholder domains. They demonstrate layout, not facts to copy. Replace values with verified information. Pass the embeds array to the supported send/edit/thread action.

### Release announcement

Short benefit, scope, inline version/access, grouped actions and meaningful full-width artwork. Keep a detailed changelog elsewhere when appropriate.

```json
{
  "embeds": [
    {
      "title": "New language pack available",
      "url": "https://example.org/releases/1.2.0",
      "description": "Play the classic adventure in your language. Menus, notes and level names are translated; original voices remain unchanged.",
      "color": 2600544,
      "fields": [
        {"name": "Version", "value": "1.2.0", "inline": true},
        {"name": "Access", "value": "Free", "inline": true},
        {"name": "Get started", "value": "[Download](https://example.org/download) · [Installation](https://example.org/docs)\n[Community](https://example.org/community) · [Store](https://example.org/game)", "inline": false}
      ],
      "image": {"url": "https://example.org/cover.png"},
      "footer": {"text": "Community translations"}
    }
  ]
}
```

### Status or incident

State actual impact and current status, then the next action. Do not fabricate measurements or recovery.

```json
{
  "embeds": [
    {
      "title": "Service restored",
      "description": "Search is responding normally again. We are monitoring recovery.",
      "color": 3066993,
      "fields": [
        {"name": "Status", "value": "Operational", "inline": true},
        {"name": "Impact", "value": "Search only", "inline": true},
        {"name": "Next update", "value": "See the [incident timeline](https://example.org/status).", "inline": false}
      ]
    }
  ]
}
```

### Welcome and onboarding

Friendly concise lead, actionable verified links. Keep mandatory rules visible if requested.

```json
{
  "embeds": [
    {
      "title": "Welcome to the community",
      "description": "Glad you're here! Read the guidelines, introduce yourself, then explore the channels.",
      "color": 5793266,
      "fields": [
        {"name": "Start here", "value": "[Community guidelines](https://example.org/rules)\n[Getting started](https://example.org/start)", "inline": false},
        {"name": "Need help?", "value": "[Support](https://example.org/support)", "inline": false}
      ]
    }
  ]
}
```

For events, prioritize local date/time/timezone, location and attendance link. For moderation, prioritize action, reason, scope and appeal without exposing private information. For technical reports, lead with findings, measurements, evidence and next steps. Longer embeds are appropriate when readers need the details.

## Pre-send review

- Is the first screen useful and the headline specific? Is the information accurate and complete for the request?
- Are related compact facts inline? Do fields still make sense when stacked?
- Are links labeled and grouped, and invite URLs readable? Are visual assets intentional and authorized?
- Are redundant copy, filler fields, duplicate artwork and unnecessary decoration removed?
- Is important information readable without color or images?
- Are the writable schema, mention policy and actual API limits satisfied? Up to 10 embeds, 256 title characters, 4096 description characters, 25 fields per embed, 256 field-name characters, 1024 field-value characters, 2048 footer characters, 256 author-name characters, and 6000 combined text characters across embeds.
- For edits, preserve unrelated text/attachments. Use dry_run if requested; it validates the payload, not client rendering.

## Verify delivery without unnecessary work

For ordinary posts, stop after a successful API receipt confirming the intended message and destination. A targeted read is useful for an uncertain write, an important state change or an explicit verification request; do not repeat confirmed reads just to prove success. A receipt confirms delivery, not appearance or every rendered field. Report visual verification only if actually performed.

Visual inspection is optional: perform it only when explicitly requested or important to the task and a suitable authorized viewer or screenshot is already available. Do not launch browsers, enumerate tabs, investigate logged-in sessions, request credentials or attempt login solely to inspect an ordinary embed. If rendering cannot be inspected readily, report delivery and leave visual confirmation to the user. Never resend or edit a confirmed post merely because visual inspection is unavailable.

Do not turn editorial targets into rigid runtime validation or automatic rewriting. A plain message is preferable when structure or visual emphasis adds nothing.

## References

- [Discord API: embed object and limits](https://docs.discord.com/developers/resources/message#embed-object)
- [Discord's embed guidance](https://discord.com/safety/using-webhooks-and-embeds)
- [Discord Markdown reference](https://support.discord.com/hc/en-us/articles/210298617-Markdown-Text-101-Chat-Formatting-Bold-Italic-Underline)
