"""Forum and media channel administration with targeted tag mutations."""

from .scope import is_snowflake

ACTIONS = frozenset({"list_forum_tags", "create_forum_tag", "update_forum_tag",
                     "delete_forum_tag", "update_forum", "set_post_tags"})
TAG_MUTATIONS = frozenset({"create_forum_tag", "update_forum_tag", "delete_forum_tag"})
REQUIRE_TAG = 1 << 4


class ForumError(ValueError):
    """Invalid input or unverified forum metadata."""


class ForumWriteUnconfirmed(Exception):
    """A write may have reached Discord without a confirmed response."""

    def __init__(self, status=None):
        self.status = status


def _id(value):
    if not is_snowflake(value):
        raise ForumError("A valid Discord snowflake string is required.")
    return value


def _forum(obj, channel_id, guild_id=None):
    if (not isinstance(obj, dict) or obj.get("id") != channel_id
            or obj.get("type") not in (15, 16) or not is_snowflake(obj.get("guild_id"))
            or (guild_id is not None and obj["guild_id"] != guild_id)):
        raise ForumError("Discord did not confirm the forum/media channel.")
    return obj


def _tags(obj):
    rows = obj.get("available_tags")
    if not isinstance(rows, list) or len(rows)>20:
        raise ForumError("Discord returned invalid forum tags.")
    result = []
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or not is_snowflake(row.get("id"))
                or row["id"] in seen or not isinstance(row.get("name"), str)
                or type(row.get("moderated")) is not bool):
            raise ForumError("Discord returned invalid forum tag metadata.")
        _emoji(row)
        seen.add(row["id"])
        result.append({key:row.get(key) for key in ("id","name","moderated","emoji_id","emoji_name")})
    return result


def _flags(obj):
    flags = obj.get("flags")
    if type(flags) is not int or flags<0:
        raise ForumError("Discord did not confirm channel flags.")
    return flags


def _emoji(args):
    result={}
    if "emoji_id" in args or "emoji_name" in args:
        id_,name=args.get("emoji_id"),args.get("emoji_name")
        if id_ is not None:_id(id_)
        if name is not None and (not isinstance(name,str) or not name.strip() or len(name)>100):
            raise ForumError("emoji_name must be a nonempty Unicode emoji string or null.")
        if id_ is not None and name is not None:
            raise ForumError("Provide only one of emoji_id or emoji_name.")
        result={"emoji_id":id_,"emoji_name":name}
    return result


def _tag_change(action,args):
    result={}
    if action!="create_forum_tag":
        _id(args.get("tag_id"))
    if action=="delete_forum_tag":
        return result
    if "tag_name" in args or action=="create_forum_tag":
        name=args.get("tag_name")
        if not isinstance(name,str) or not name.strip() or len(name)>20:
            raise ForumError("tag_name must contain 1 to 20 characters.")
        result["name"]=name
    if "moderated" in args:
        if type(args["moderated"]) is not bool:raise ForumError("moderated must be a boolean.")
        result["moderated"]=args["moderated"]
    result.update(_emoji(args))
    if not result:raise ForumError("Provide a tag field to change.")
    return result


def _settings(args):
    result={}
    for key,choices in (("default_sort_order",(0,1,None)),("default_forum_layout",(0,1,2))):
        if key in args:
            val=args[key]
            if not (type(val) is int and val in choices or val is None and None in choices):
                raise ForumError(f"Invalid {key}.")
            result[key]=val
    if "default_thread_rate_limit_per_user" in args:
        val=args["default_thread_rate_limit_per_user"]
        if type(val) is not int or not 0<=val<=21600:raise ForumError("Invalid default thread slowmode.")
        result["default_thread_rate_limit_per_user"]=val
    if "default_reaction_emoji" in args:
        val=args["default_reaction_emoji"]
        if val is None:result["default_reaction_emoji"]=None
        elif isinstance(val,dict) and set(val)<={"emoji_id","emoji_name"}:
            emoji=_emoji(val)
            if not emoji or not any(emoji.values()):raise ForumError("Provide a default reaction emoji or null.")
            result["default_reaction_emoji"]=emoji
        else:raise ForumError("Invalid default reaction emoji.")
    if "requires_tag" in args and type(args["requires_tag"]) is not bool:
        raise ForumError("requires_tag must be a boolean.")
    if not result and "requires_tag" not in args:raise ForumError("Provide a forum setting to change.")
    return result


def _uncertain():
    return {"error":"Discord did not confirm the requested forum change. Inspect current state before retrying.","retry_safe":False}


def _post(obj,channel,guild=None,parent=None):
    if (not isinstance(obj,dict) or obj.get("id")!=channel or obj.get("type")!=11
            or not is_snowflake(obj.get("parent_id")) or not is_snowflake(obj.get("guild_id"))
            or (guild is not None and obj["guild_id"]!=guild)
            or (parent is not None and obj["parent_id"]!=parent)):
        raise ForumError("Discord did not confirm the forum post identity.")
    return obj


def execute(action,args,request):
    channel=_id(args.get("channel_id"))
    path=f"/channels/{channel}"
    dry=args.get("dry_run") is True
    if action=="set_post_tags":
        tags=args.get("applied_tags")
        if not isinstance(tags,list) or len(tags)>5 or not all(is_snowflake(t) for t in tags) or len(set(tags))!=len(tags):
            raise ForumError("applied_tags must contain at most five distinct tag IDs.")
        body={"applied_tags":tags}
        if dry:return {"dry_run":True,"method":"PATCH","path":path,"body":body}
        current=_post(request("GET",path),channel)
        if not isinstance(current.get("thread_metadata"),dict) or current["thread_metadata"].get("archived") is not False:
            raise ForumError("Reopen the post explicitly before changing tags.")
        parent=_forum(request("GET",f"/channels/{current['parent_id']}"),current["parent_id"],current["guild_id"])
        if not set(tags)<={t["id"] for t in _tags(parent)}:
            raise ForumError("A tag is unavailable in the parent forum.")
        if not tags and _flags(parent)&REQUIRE_TAG:
            raise ForumError("The forum requires at least one tag.")
        response=request("PATCH",path,body)
        try:
            confirmed=_post(response,channel,current["guild_id"],current["parent_id"])
            actual=confirmed.get("applied_tags")
            if not isinstance(actual,list) or not all(is_snowflake(t) for t in actual) or set(actual)!=set(tags):
                return _uncertain()
        except ForumError:return _uncertain()
        return {"success":True,"channel_id":channel,"applied_tags":actual}
    if action in TAG_MUTATIONS:
        change=_tag_change(action,args)
        if dry:
            return {"dry_run":True,"method":"PATCH","path":path,"tag_operation":action,
                    "tag_id":args.get("tag_id"),"tag_fields":change,"requires_current_tags":True,
                    "note":"Discord replaces the entire available_tags array; execution preserves unrelated tags."}
    elif action=="update_forum":
        body=_settings(args)
        if dry:
            return {"dry_run":True,"method":"PATCH","path":path,"body":body,
                    "requires_tag":args.get("requires_tag"),"requires_current_flags":"requires_tag" in args}
    current=_forum(request("GET",path),channel)
    if action=="list_forum_tags":
        return {"success":True,"channel_id":channel,"tags":_tags(current),"requires_tag":bool(_flags(current)&REQUIRE_TAG)}
    if action=="update_forum":
        if current["type"]==16 and "default_forum_layout" in body:
            raise ForumError("Forum layout is not supported for media channels.")
        if "requires_tag" in args:
            if args["requires_tag"] and not _tags(current):raise ForumError("Create a tag before requiring tags.")
            flags=_flags(current)
            body["flags"]=(flags|REQUIRE_TAG) if args["requires_tag"] else (flags&~REQUIRE_TAG)
        response=request("PATCH",path,body)
        try:
            receipt=_forum(response,channel,current["guild_id"])
            if receipt["type"]!=current["type"] or any(receipt.get(k)!=v for k,v in body.items()):
                return _uncertain()
        except ForumError:return _uncertain()
        return {"success":True,"channel_id":channel,"settings":body}
    old=_tags(current)
    target=args.get("tag_id")
    if action=="create_forum_tag":
        if len(old)>=20:raise ForumError("Discord allows at most 20 available tags.")
        desired=old+[{"moderated":False,"emoji_id":None,"emoji_name":None,**change}]
    else:
        if target not in {t["id"] for t in old}:raise ForumError("The requested tag is not in this forum.")
        desired=[({**t,**change} if t["id"]==target else t) for t in old
                 if action!="delete_forum_tag" or t["id"]!=target]
        if not desired and _flags(current)&REQUIRE_TAG:
            raise ForumError("Cannot remove the last tag while the forum requires tags.")
    response=request("PATCH",path,{"available_tags":desired})
    try:
        receipt=_forum(response,channel,current["guild_id"])
        if receipt["type"]!=current["type"]:return _uncertain()
        actual=_tags(receipt)
        existing={t["id"]:t for t in old}
        expected={t["id"]:t for t in desired if "id" in t}
        if {t["id"]:t for t in actual if t["id"] in existing}!=expected:return _uncertain()
        new=[t for t in actual if t["id"] not in existing]
        if action=="create_forum_tag":
            if len(new)!=1 or any(new[0].get(k)!=v for k,v in desired[-1].items()):return _uncertain()
            return {"success":True,"channel_id":channel,"tag":new[0]}
        if new:return _uncertain()
    except ForumError:return _uncertain()
    return {"success":True,"channel_id":channel,**({"deleted_tag_id":target} if action=="delete_forum_tag" else {"tag":expected[target]})}
