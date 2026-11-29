"""Discord guild scheduled events (one-off events and lifecycle)."""
from datetime import datetime
from urllib.parse import urlencode
from .admin_common import AdminError, ident, integer, text, resource, preview, uncertain

ACTIONS=frozenset({"list_scheduled_events","get_scheduled_event","create_scheduled_event",
                   "update_scheduled_event","delete_scheduled_event","list_event_users"})
READ=frozenset({"list_scheduled_events","get_scheduled_event","list_event_users"})
FIELDS=("id","guild_id","name","description","channel_id","entity_type","entity_metadata",
        "privacy_level","status","scheduled_start_time","scheduled_end_time","user_count","recurrence_rule")

def timestamp(value):
    try:
        if not isinstance(value,str) or len(value)>64 or "T" not in value:raise ValueError
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None:raise ValueError
        return dt
    except ValueError:raise AdminError("Event times must be ISO 8601 timestamps with timezone.") from None

def summary(obj,guild,target=None):
    row=resource(obj,guild,target)
    return {key:row[key] for key in FIELDS if key in row}

def build(args,create=False):
    body={}
    if create or "name" in args:body["name"]=text(args.get("name"),100,"name")
    if create or "entity_type" in args:body["entity_type"]=integer(args.get("entity_type"),1,3,"entity_type")
    if create:body["privacy_level"]=2
    if "description" in args:body["description"]=None if args["description"] is None else text(args["description"],1000,"description")
    if create or "scheduled_start_time" in args:
        timestamp(args.get("scheduled_start_time"));body["scheduled_start_time"]=args["scheduled_start_time"]
    if "scheduled_end_time" in args:
        timestamp(args["scheduled_end_time"]);body["scheduled_end_time"]=args["scheduled_end_time"]
    if "channel_id" in args:
        body["channel_id"]=None if args["channel_id"] is None else ident(args["channel_id"])
    if "location" in args:body["entity_metadata"]={"location":text(args["location"],100,"location")}
    if "status" in args:
        if create:raise AdminError("Create events in scheduled state; update status separately.")
        body["status"]=integer(args["status"],1,4,"status")
    if not body:raise AdminError("Provide at least one event field to update.")
    if "scheduled_start_time" in body and "scheduled_end_time" in body and timestamp(body["scheduled_end_time"])<=timestamp(body["scheduled_start_time"]):
        raise AdminError("Event end must be after its start.")
    return body

def validate(body,current=None):
    effective={**(current or {}),**body}
    kind=effective.get("entity_type")
    if type(kind) is not int or kind not in (1,2,3):raise AdminError("Invalid event entity type.")
    if kind==3:
        if effective.get("channel_id") is not None:raise AdminError("External events cannot specify a voice or stage channel.")
        meta=effective.get("entity_metadata")
        if not isinstance(meta,dict):raise AdminError("External events require a location.")
        text(meta.get("location"),100,"location")
        timestamp(effective.get("scheduled_end_time"))
        if current is None or ("entity_type" in body and current.get("entity_type")!=3):
            if "entity_metadata" not in body or "scheduled_end_time" not in body:
                raise AdminError("Changing to external requires location and end time.")
            body["channel_id"]=None
    else:
        ident(effective.get("channel_id"))
        if body.get("entity_metadata") is not None:raise AdminError("Location is only supported for external events.")
    if effective.get("scheduled_end_time") is not None and timestamp(effective["scheduled_end_time"])<=timestamp(effective.get("scheduled_start_time")):
        raise AdminError("Event end must be after its start.")
    if current and "status" in body and body["status"]!=current.get("status") and (current.get("status"),body["status"]) not in ((1,2),(1,4),(2,3)):
        raise AdminError("Invalid scheduled event status transition.")
    return effective

def execute(action,args,request):
    guild=ident(args.get("guild_id"));path=f"/guilds/{guild}/scheduled-events"
    if action=="list_scheduled_events":
        rows=request("GET",path+"?with_user_count=true")
        if not isinstance(rows,list):raise AdminError("Invalid scheduled event listing.")
        return {"success":True,"events":[summary(row,guild) for row in rows]}
    create=action=="create_scheduled_event"
    target=None if create else ident(args.get("event_id"))
    if target:path+="/"+target
    if action=="get_scheduled_event":
        return {"success":True,"event":summary(request("GET",path+"?with_user_count=true"),guild,target)}
    if action=="list_event_users":
        limit=args.get("limit") or 50
        query={"limit":limit,"with_member":"false"}
        if "before" in args and "after" in args:raise AdminError("Use either before or after, not both.")
        for key in ("before","after"):
            if key in args:query[key]=ident(args[key])
        rows=request("GET",path+"/users?"+urlencode(query))
        if not isinstance(rows,list) or len(rows)>limit:raise AdminError("Invalid event subscriber listing.")
        users=[]
        for row in rows:
            if not isinstance(row,dict) or row.get("guild_scheduled_event_id")!=target or not isinstance(row.get("user"),dict):
                raise AdminError("Invalid event subscriber identity.")
            users.append({"user_id":ident(row["user"].get("id"))})
        if len({row["user_id"] for row in users})!=len(users):raise AdminError("Duplicate event subscriber IDs.")
        return {"success":True,"users":users,"next_after":users[-1]["user_id"] if len(users)==limit else None,
                "next_before":users[0]["user_id"] if len(users)==limit else None}
    dry=args.get("dry_run") is True
    if action=="delete_scheduled_event":
        if dry:return preview("DELETE",path)
        if request("DELETE",path) is not None:return uncertain()
        return {"success":True,"event_id":target}
    body=build(args,create)
    method="POST" if create else "PATCH"
    if create:effective=validate(body)
    if dry:return preview(method,path,body,**({} if create else {"requires_current_event":True}))
    if not create:
        current=resource(request("GET",path),guild,target)
        effective=validate(body,current)
    if effective["entity_type"] in (1,2) and (create or "channel_id" in body or "entity_type" in body):
        channel=effective["channel_id"]
        obj=resource(request("GET",f"/channels/{channel}"),guild,channel)
        if obj.get("type")!={1:13,2:2}[effective["entity_type"]]:raise AdminError("Event channel type does not match entity type.")
    response=request(method,path,body)
    try:
        confirmed=summary(response,guild,target)
        for key,value in body.items():
            actual=confirmed.get(key)
            if key in ("scheduled_start_time","scheduled_end_time"):
                if timestamp(actual)!=timestamp(value):return uncertain()
            elif actual!=value:return uncertain()
    except AdminError:return uncertain()
    return {"success":True,"event":confirmed}
