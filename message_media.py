"""Bounded, read-only projection of Discord message content, including Components V2."""
from urllib.parse import urlsplit

_CDN_HOSTS = frozenset({
    "cdn.discordapp.com", "media.discordapp.net",
    "images-ext-1.discordapp.net", "images-ext-2.discordapp.net",
})
_MEDIA_FIELDS = (
    "id", "attachment_id", "url", "proxy_url", "width", "height",
    "content_type", "flags", "loading_state",
)
_MAX_COMPONENTS = 100
_MAX_COMPONENT_DEPTH = 8
_MAX_SNAPSHOTS = 10
_MAX_COMPONENT_MEDIA = 100
_MAX_GALLERY_ITEMS = 10
_MAX_COMPONENT_TEXT = 100
_HAS_SNAPSHOT = 1 << 14
_IS_COMPONENTS_V2 = 1 << 15


def _pick(value, keys):
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in keys if key in value}


def _discord_media_url(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and parsed.hostname in _CDN_HOSTS
                and not parsed.username and not parsed.password
                and parsed.port in (None, 443))
    except ValueError:
        return False


def _inspection_url(item):
    # Never turn a component's arbitrary external URL or attachment:// reference
    # into a network request. The native vision tool enforces network safety.
    for field in ("url", "proxy_url"):
        value = item.get(field)
        if _discord_media_url(value):
            return value
    return None


def attachment_summary(items):
    if not isinstance(items, list):
        return None
    return [
        _pick(item, ("id", "filename", "title", "description", "content_type",
                     "size", "width", "height", "url", "proxy_url", "flags"))
        for item in items if isinstance(item, dict)
    ]


def embed_summary(items):
    if not isinstance(items, list):
        return None
    return [
        {**_pick(item, ("type", "title", "description", "url")),
         **{key: _pick(item[key], ("url", "proxy_url", "width", "height", "content_type"))
            for key in ("image", "thumbnail", "video", "audio")
            if isinstance(item.get(key), dict)}}
        for item in items if isinstance(item, dict)
    ]


def _components_projection(components, attachments):
    media, texts = [], []
    seen = 0
    partial = False
    attachment_ids = {x["id"]: x for x in attachments or []
                      if isinstance(x.get("id"), str)}
    attachment_names = {x["filename"]: x for x in attachments or []
                        if isinstance(x.get("filename"), str)}

    def add_media(item, path, kind, context, spoiler):
        nonlocal partial
        if not isinstance(item, dict):
            partial = True
            return
        if len(media) >= _MAX_COMPONENT_MEDIA:
            partial = True
            return
        data = _pick(item, _MEDIA_FIELDS)
        attachment_id = data.get("attachment_id")
        linked = attachment_ids.get(attachment_id) if isinstance(attachment_id, str) else None
        source = data.get("url")
        if linked is None and isinstance(source, str) and source.startswith("attachment://"):
            linked = attachment_names.get(source.removeprefix("attachment://"))
        # Resolve only against attachments in this same content object, never
        # against other messages or external URLs.
        candidate = _inspection_url(data)
        if candidate is None and linked is not None:
            candidate = _inspection_url(linked)
        if linked is not None:
            for key in ("filename", "size", "content_type", "width", "height"):
                if key not in data and key in linked:
                    data[key] = linked[key]
        media.append({
            "kind": kind, "path": path, **data,
            **_pick(context, ("description", "name", "size")),
            "spoiler": spoiler,
            "inspection_url": candidate,
        })

    def walk(items, path, depth, inherited_spoiler=False, *, single=False):
        nonlocal seen, partial
        if not isinstance(items, list):
            partial = True
            return
        if depth > _MAX_COMPONENT_DEPTH:
            partial = True
            return
        for index, node in enumerate(items):
            if seen >= _MAX_COMPONENTS:
                partial = True
                return
            seen += 1
            node_path = path if single else f"{path}[{index}]"
            if not isinstance(node, dict):
                partial = True
                continue
            kind = node.get("type")
            spoiler = inherited_spoiler or node.get("spoiler") is True
            if kind == 10:
                text = node.get("content")
                if isinstance(text, str) and len(texts) < _MAX_COMPONENT_TEXT:
                    texts.append({"path": node_path, "content": text[:4000], "spoiler": spoiler})
                    if len(text) > 4000:
                        partial = True
                else:
                    partial = True
            elif kind == 11:
                add_media(node.get("media"), node_path + ".media", "thumbnail", node, spoiler)
            elif kind == 12:
                gallery = node.get("items")
                if not isinstance(gallery, list):
                    partial = True
                else:
                    if len(gallery) > _MAX_GALLERY_ITEMS:
                        partial = True
                    for j, item in enumerate(gallery[:_MAX_GALLERY_ITEMS]):
                        if len(media) >= _MAX_COMPONENT_MEDIA:
                            partial = True
                            break
                        if not isinstance(item, dict):
                            partial = True
                            continue
                        add_media(item.get("media"), f"{node_path}.items[{j}].media",
                                  "gallery", item, spoiler or item.get("spoiler") is True)
            elif kind == 13:
                add_media(node.get("file"), node_path + ".file", "file", node, spoiler)
            elif kind not in (1, 2, 3, 5, 6, 7, 8, 9, 14, 17):
                # Unknown components are not equivalent to empty content.
                partial = True
            if "components" in node:
                walk(node["components"], node_path + ".components", depth + 1, spoiler)
            if "accessory" in node:
                if isinstance(node["accessory"], dict):
                    # Preserve an accurate path for section accessories.
                    walk([node["accessory"]], node_path + ".accessory", depth + 1, spoiler, single=True)
                else:
                    partial = True

    if components is not None:
        walk(components, "components", 0)
    result = {"component_media": media, "component_text": texts, "component_count": seen}
    if partial:
        result["components_partial"] = True
    return result


def _content_projection(msg):
    attachments = attachment_summary(msg.get("attachments"))
    embeds = embed_summary(msg.get("embeds"))
    result = {
        "content": msg.get("content"), "attachments": attachments, "embeds": embeds,
        **_pick(msg, ("type", "flags", "timestamp", "edited_timestamp")),
    }
    if "components" in msg or (type(msg.get("flags")) is int and msg["flags"] & _IS_COMPONENTS_V2):
        result.update(_components_projection(msg.get("components"), attachments))
        if not isinstance(msg.get("components"), list):
            result["components_partial"] = True
    return result


def _visible(content):
    return bool(content.get("content") or content.get("attachments") or content.get("embeds")
                or content.get("component_media") or content.get("component_text"))


def project_message_content(msg):
    result = _content_projection(msg)
    flags = msg.get("flags")
    snapshots = msg.get("message_snapshots")
    reference = msg.get("message_reference")
    forwarded = ((type(flags) is int and bool(flags & _HAS_SNAPSHOT))
                 or (isinstance(reference, dict) and reference.get("type") == 1))
    partial = False
    if "message_snapshots" in msg or forwarded:
        result["message_snapshots"] = []
        if not isinstance(snapshots, list) or (forwarded and not snapshots):
            partial = True
        else:
            for entry in snapshots[:_MAX_SNAPSHOTS]:
                if not isinstance(entry, dict) or not isinstance(entry.get("message"), dict):
                    partial = True
                    continue
                snapshot = _content_projection(entry["message"])
                # Discord currently limits nesting to one level. Never fetch the
                # original message or interpret a snapshot as a separate target.
                if entry["message"].get("message_snapshots"):
                    snapshot["components_partial"] = True
                result["message_snapshots"].append(snapshot)
            if len(snapshots) > _MAX_SNAPSHOTS:
                partial = True
        if partial:
            result["snapshots_partial"] = True
    if isinstance(msg.get("message_reference"), dict):
        result["message_reference"] = _pick(
            msg["message_reference"], ("type", "message_id", "channel_id", "guild_id"))
    contents = [result, *result.get("message_snapshots", [])]
    if not any(_visible(content) for content in contents):
        result["content_visibility"] = "unknown_or_empty"
    return result


def message_read_warnings(messages):
    """Tool-level advisory, not permission or visual verification claims."""
    warnings = []
    unknown, partial, media, forwarded, missing_url = [], [], [], [], []
    for message in messages:
        mid = message["id"]
        contents = [message, *message.get("message_snapshots", [])]
        if message.get("content_visibility") == "unknown_or_empty":
            unknown.append(mid)
        if message.get("snapshots_partial") or any(x.get("components_partial") for x in contents):
            partial.append(mid)
        if any(x.get("attachments") or x.get("component_media") or
               any(any(key in e for key in ("image", "thumbnail", "video", "audio"))
                   for e in x.get("embeds") or []) for x in contents):
            media.append(mid)
        if "message_snapshots" in message and (message.get("message_snapshots") or message.get("snapshots_partial")):
            forwarded.append(mid)
        if any(item.get("inspection_url") is None
               for content in contents for item in content.get("component_media", [])):
            missing_url.append(mid)
    if unknown:
        warnings.append({
            "code": "MESSAGE_CONTENT_UNKNOWN_OR_EMPTY", "message_ids": unknown,
            "message": "Discord returned empty or unavailable content. This is not proof of an empty or image-free message; MESSAGE_CONTENT restrictions or unsupported data may apply. Do not infer a visual match, guess a target, broaden reactions, or search for credentials. If identity remains ambiguous, ask for the exact message link/ID or the distinguishing image.",
        })
    if partial:
        warnings.append({
            "code": "MESSAGE_PROJECTION_PARTIAL", "message_ids": partial,
            "message": "Some snapshot or component data could not be projected. Do not infer that omitted media is absent or use incomplete data to guess a reaction target.",
        })
    if media:
        warnings.append({
            "code": "MEDIA_METADATA_ONLY", "message_ids": media,
            "message": "These are media metadata, not inspected image pixels. When visual identity matters, use native vision_analyze on the relevant Discord CDN inspection_url or attachment URL. Keep signed URLs intact; after an expired URL, read the exact message once to refresh it. If media still cannot be inspected, report that limitation and ask for an exact target rather than guessing.",
        })
    if missing_url:
        warnings.append({
            "code": "MEDIA_INSPECTION_URL_UNAVAILABLE", "message_ids": missing_url,
            "message": "At least one component has no supported Discord CDN inspection URL. Do not follow arbitrary external links or invent URLs. If that media is needed to identify a post, ask for the exact message link/ID or a usable reference.",
        })
    if forwarded:
        warnings.append({
            "code": "FORWARDED_MESSAGE", "message_ids": forwarded,
            "message": "Inspect media and text inside message_snapshots, including component_media and component_text. For a reaction to the forwarded post, use the enclosing message ID in this channel, not the original message_reference ID.",
        })
    return warnings
