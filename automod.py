"""Native Discord Auto Moderation rule administration."""
from .admin_common import AdminError, ident, integer, text, ids, resource, preview, uncertain

ACTIONS=frozenset({"list_automod_rules","get_automod_rule","create_automod_rule","update_automod_rule","delete_automod_rule"})
READ=frozenset({"list_automod_rules","get_automod_rule"})
TRIGGERS={1:{"keyword_filter","regex_patterns","allow_list"},3:set(),4:{"presets","allow_list"},
          5:{"mention_total_limit","mention_raid_protection_enabled"},6:{"keyword_filter","regex_patterns","allow_list"}}

def metadata(value,kind=None):
    allowed=set().union(*TRIGGERS.values()) if kind is None else TRIGGERS[kind]
    if not isinstance(value,dict) or set(value)-allowed:
        raise AdminError("Invalid trigger metadata for this AutoMod trigger.")
    for key,items in value.items():
        if key in ("keyword_filter","regex_patterns","allow_list"):
            count=10 if key=="regex_patterns" else (100 if key=="allow_list" and kind in (1,6) else 1000)
            maximum=260 if key=="regex_patterns" else 60
            if not isinstance(items,list) or len(items)>count:
                raise AdminError(f"Invalid {key} list length.")
            for item in items:text(item,maximum,key)
        elif key=="presets":
            if not isinstance(items,list) or not 1<=len(items)<=3 or any(type(x) is not int or x not in (1,2,3) for x in items) or len(set(items))!=len(items):
                raise AdminError("presets must contain distinct values 1, 2 or 3.")
        elif key=="mention_total_limit":integer(items,1,50,key)
        elif type(items) is not bool:raise AdminError(f"{key} must be boolean.")
    if kind in (1,6) and not (value.get("keyword_filter") or value.get("regex_patterns")):
        raise AdminError("Keyword rules require keywords or regex patterns.")
    if kind==4 and not value.get("presets"):raise AdminError("Preset rules require presets.")
    if kind==5 and "mention_total_limit" not in value:raise AdminError("Mention-spam rules require mention_total_limit.")
    return value

def actions(value,kind=None):
    if not isinstance(value,list) or not 1<=len(value)<=3:
        raise AdminError("Provide 1 to 3 AutoMod actions.")
    seen=set()
    for item in value:
        if not isinstance(item,dict) or set(item)-{"type","metadata"}:
            raise AdminError("Invalid AutoMod action.")
        t=item.get("type")
        if type(t) is not int or t not in (1,2,3,4) or t in seen:
            raise AdminError("Invalid or duplicate AutoMod action type.")
        seen.add(t)
        m=item.get("metadata",{})
        allowed={1:{"custom_message"},2:{"channel_id"},3:{"duration_seconds"},4:set()}[t]
        if not isinstance(m,dict) or set(m)-allowed:raise AdminError("Invalid AutoMod action metadata.")
        if t==1 and m.get("custom_message") is not None:text(m["custom_message"],150,"custom_message")
        if t==2:ident(m.get("channel_id"))
        if t==3:
            integer(m.get("duration_seconds"),1,2419200,"duration_seconds")
            if kind is not None and kind not in (1,5):raise AdminError("Timeout is only supported for keyword and mention-spam rules.")
        if kind is not None and ((t==4 and kind!=6) or (t==1 and kind==6)):
            raise AdminError("Incompatible profile/message AutoMod action.")
    return value

def build(args,create=False,kind=None):
    b={}
    if create or "name" in args:b["name"]=text(args.get("name"),100,"name")
    if create:
        kind=args.get("trigger_type")
        if type(kind) is not int or kind not in TRIGGERS:raise AdminError("Unsupported AutoMod trigger type.")
        b["trigger_type"]=kind
    elif "trigger_type" in args:raise AdminError("AutoMod trigger_type cannot be changed.")
    if create or "event_type" in args:
        event=args.get("event_type",2 if kind==6 else 1)
        integer(event,1,2,"event_type")
        if kind is not None and event!=(2 if kind==6 else 1):raise AdminError("event_type does not match trigger_type.")
        b["event_type"]=event
    if create or "trigger_metadata" in args:b["trigger_metadata"]=metadata(args.get("trigger_metadata",{}),kind)
    if create or "automod_actions" in args:b["actions"]=actions(args.get("automod_actions"),kind)
    if create or "enabled" in args:
        enabled=args.get("enabled",False)
        if type(enabled) is not bool:raise AdminError("enabled must be boolean.")
        b["enabled"]=enabled
    for key,n in (("exempt_roles",20),("exempt_channels",50)):
        if key in args:b[key]=ids(args[key],n)
    if not b:raise AdminError("Provide at least one rule field to change.")
    return b

def _matches(actual, expected):
    """Compare explicit writable fields; Discord may add optional defaults."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(_matches(actual.get(k), v) for k, v in expected.items())
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False
        if expected and all(isinstance(item, dict) for item in expected):
            if not all(isinstance(item, dict) for item in actual):
                return False
            indexed = {item.get("type"): item for item in actual if type(item.get("type")) is int}
            return len(indexed) == len(expected) and all(_matches(indexed.get(item["type"]), item) for item in expected)
        return sorted(map(repr, actual)) == sorted(map(repr, expected))
    return type(actual) is type(expected) and actual == expected


def execute(action,args,request):
    guild=ident(args.get("guild_id"))
    path=f"/guilds/{guild}/auto-moderation/rules"
    if action=="list_automod_rules":
        rows=request("GET",path)
        if not isinstance(rows,list):raise AdminError("Invalid AutoMod rule listing.")
        return {"success":True,"rules":[resource(row,guild) for row in rows]}
    create=action=="create_automod_rule"
    target=None if create else ident(args.get("rule_id"))
    if target:path+="/"+target
    if action=="get_automod_rule":return {"success":True,"rule":resource(request("GET",path),guild,target)}
    dry=args.get("dry_run") is True
    if action=="delete_automod_rule":
        if dry:return preview("DELETE",path)
        if request("DELETE",path) is not None:return uncertain()
        return {"success":True,"rule_id":target}
    body=build(args,create)
    method="POST" if create else "PATCH"
    if dry:return preview(method,path,body,**({} if create else {"requires_current_rule":True}))
    if not create:
        current=resource(request("GET",path),guild,target)
        kind=current.get("trigger_type")
        if type(kind) is not int or kind not in TRIGGERS:raise AdminError("Unsupported existing AutoMod trigger.")
        body=build(args,kind=kind)
    response=request(method,path,body)
    try:
        confirmed=resource(response,guild,target)
        if not _matches(confirmed, body):
            return uncertain()
    except AdminError:return uncertain()
    return {"success":True,"rule":confirmed}
