"""Validation of writable Discord rich embed fields."""

from datetime import datetime
from urllib.parse import urlsplit


class EmbedError(ValueError):
    """Invalid caller-provided embed."""


def _object(value, allowed, label, required=()):
    if not isinstance(value, dict) or set(value)-set(allowed) or not set(required)<=set(value):
        raise EmbedError(f"Invalid {label} fields.")


def _text(value, limit, label):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>limit:
        raise EmbedError(f"{label} must contain 1 to {limit} characters.")
    return len(value.strip())


def _url(value, attachment_names=()):
    if isinstance(value,str) and value.startswith("attachment://"):
        filename=value[len("attachment://"):]
        if (filename not in attachment_names or
                not filename.lower().endswith((".jpg",".jpeg",".png",".webp",".gif"))
                or any(c.isspace() or ord(c)<32 or ord(c)==127 for c in filename)
                or any(c in filename for c in "/\\?#")):
            raise EmbedError("An attachment image must reference a matching uploaded image filename.")
        return
    if not isinstance(value,str) or not value or any(c.isspace() or ord(c)<32 or ord(c)==127 for c in value):
        raise EmbedError("Embed URLs must be valid HTTP(S) URLs.")
    try:
        parsed=urlsplit(value)
        if parsed.scheme not in ("http","https") or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError
        parsed.port
    except ValueError:
        raise EmbedError("Embed URLs must be HTTP(S) without credentials.") from None


def validate_embeds(value, *, attachment_names=()):
    if not isinstance(value,list) or len(value)>10:
        raise EmbedError("embeds must be a list of up to 10 rich embeds.")
    total=0
    for embed in value:
        _object(embed,("title","description","url","timestamp","color","footer","image","thumbnail","author","fields"),"embed")
        if not any(key in embed for key in ("title","description","footer","image","thumbnail","author","fields")):
            raise EmbedError("An embed must include visible content.")
        for key,limit in (("title",256),("description",4096)):
            if key in embed:total+=_text(embed[key],limit,key)
        if "color" in embed and (type(embed["color"]) is not int or not 0<=embed["color"]<=0xFFFFFF):
            raise EmbedError("Embed color must be an RGB integer from 0 to 16777215.")
        if "url" in embed:_url(embed["url"])
        if "timestamp" in embed:
            value_=embed["timestamp"]
            try:
                if not isinstance(value_,str) or "T" not in value_ or datetime.fromisoformat(value_.replace("Z","+00:00")).tzinfo is None:
                    raise ValueError
            except ValueError:
                raise EmbedError("Embed timestamp must be ISO 8601 with a timezone.") from None
        for key in ("image","thumbnail"):
            if key in embed:
                _object(embed[key],("url",),key,("url",))
                _url(embed[key]["url"], attachment_names)
        for key,text_key,limit,allowed in (
            ("author","name",256,("name","url","icon_url")),
            ("footer","text",2048,("text","icon_url")),
        ):
            if key in embed:
                item=embed[key]
                _object(item,allowed,key,(text_key,))
                total+=_text(item[text_key],limit,f"{key}.{text_key}")
                for url_key in ("url","icon_url"):
                    if url_key in item:_url(item[url_key])
        if "fields" in embed:
            fields=embed["fields"]
            if not isinstance(fields,list) or not 1<=len(fields)<=25:
                raise EmbedError("Embed fields must contain 1 to 25 entries.")
            for field in fields:
                _object(field,("name","value","inline"),"embed field",("name","value"))
                total+=_text(field["name"],256,"field.name")+_text(field["value"],1024,"field.value")
                if "inline" in field and type(field["inline"]) is not bool:
                    raise EmbedError("Embed field inline must be a boolean.")
    if total>6000:
        raise EmbedError("Combined embed text exceeds Discord's 6000-character limit.")
    return value


def embed_schema():
    """Describe writable fields without including response-only metadata."""
    url={"type":"string","description":"HTTP(S) URL without credentials"}
    def obj(props,required=()):
        result={"type":"object","properties":props,"additionalProperties":False}
        if required:result["required"]=list(required)
        return result
    def string(n):return {"type":"string","maxLength":n}
    field=obj({"name":{**string(256),"description":"Short plain-text label."},
               "value":{**string(1024),"description":"Concise text; descriptive Markdown links belong here, not in field names."},
               "inline":{"type":"boolean","description":"True for compact related facts; narrow clients may stack them."}},("name","value"))
    image=obj({"url":{"type":"string","description":"HTTP(S) URL or attachment://filename for an image uploaded by send_message"}},("url",))
    return {"type":"array","maxItems":10,"description":"Rich embeds for send_message, edit_message or create_thread. Follow the administering-discord embed-design reference: mobile-first hierarchy, concise text, inline facts, labeled links and purposeful media. Combined text max 6000 characters. On edit, omit to preserve or pass [] to remove embeds.",
            "items":obj({"title":string(256),"description":string(4096),"url":url,
                         "color":{"type":"integer","minimum":0,"maximum":0xFFFFFF},
                         "timestamp":{"type":"string","description":"ISO 8601 with timezone"},
                         "fields":{"type":"array","maxItems":25,"items":field},
                         "image":{**image,"description":"Large main visual below the text, for relevant artwork, screenshots or evidence."},
                         "thumbnail":{**image,"description":"Small visual beside the text; best for a recognizable logo/avatar."},
                         "footer":obj({"text":string(2048),"icon_url":url},("text",)),
                         "author":obj({"name":string(256),"url":url,"icon_url":url},("name",))})}
