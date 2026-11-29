"""Read and manage Discord threads without changing normal channel operations."""

from datetime import datetime
from urllib.parse import urlencode
from .scope import is_snowflake

THREAD_TYPES = frozenset({10, 11, 12})
MEMBERSHIP = {"join_thread":"PUT","leave_thread":"DELETE",
              "add_thread_member":"PUT","remove_thread_member":"DELETE"}
ACTIONS = frozenset({"list_active_threads","list_archived_threads","update_thread",
                     "list_thread_members", *MEMBERSHIP})


class ThreadError(ValueError):
    """Invalid thread input or unconfirmed metadata."""


def _require(value):
    if not is_snowflake(value):
        raise ThreadError("A valid Discord resource ID is required.")
    return value


def _timestamp(value):
    if not isinstance(value,str) or "T" not in value or len(value)>64:
        raise ThreadError("archive_before must be an ISO 8601 timestamp with timezone.")
    try:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
    except ValueError:
        raise ThreadError("archive_before must be an ISO 8601 timestamp with timezone.") from None
    return value


def summary(obj, *, guild=None, parent=None, target=None):
    if (not isinstance(obj,dict) or not is_snowflake(obj.get("id"))
            or obj.get("type") not in THREAD_TYPES or not is_snowflake(obj.get("guild_id"))
            or not is_snowflake(obj.get("parent_id"))
            or (guild is not None and obj["guild_id"]!=guild)
            or (parent is not None and obj["parent_id"]!=parent)
            or (target is not None and obj["id"]!=target)):
        raise ThreadError("Discord did not confirm the expected thread identity.")
    metadata=obj.get("thread_metadata")
    if not isinstance(metadata,dict) or type(metadata.get("archived")) is not bool:
        raise ThreadError("Discord did not confirm thread state.")
    return {"id":obj["id"],"guild_id":obj["guild_id"],"parent_id":obj["parent_id"],
            "type":obj["type"],"name":obj.get("name"),"archived":metadata["archived"],
            "locked":metadata.get("locked"),"archive_timestamp":metadata.get("archive_timestamp"),
            "auto_archive_duration":metadata.get("auto_archive_duration"),
            "invitable":metadata.get("invitable"),"slowmode_seconds":obj.get("rate_limit_per_user"),
            "applied_tags":obj.get("applied_tags",[])}


def _page(response,**identity):
    if not isinstance(response,dict) or not isinstance(response.get("threads"),list):
        raise ThreadError("Discord returned an invalid thread listing.")
    rows=[summary(obj,**identity) for obj in response["threads"]]
    if len({row["id"] for row in rows})!=len(rows):
        raise ThreadError("Discord returned duplicate thread identities.")
    return rows


def execute(action,args,request):
    if action=="list_active_threads":
        guild=_require(args.get("guild_id"))
        rows=_page(request("GET",f"/guilds/{guild}/threads/active"),guild=guild)
        if any(row["archived"] for row in rows):
            raise ThreadError("Discord returned archived threads in the active listing.")
        return {"success":True,"threads":rows}
    channel=_require(args.get("channel_id"))
    path=f"/channels/{channel}"
    if action=="list_archived_threads":
        mode=args.get("archive_mode","public")
        routes={"public":"threads/archived/public","private":"threads/archived/private",
                "joined_private":"users/@me/threads/archived/private"}
        if not isinstance(mode,str) or mode not in routes:
            raise ThreadError("archive_mode must be public, private or joined_private.")
        query={"limit":args.get("limit") or 50}
        if mode=="joined_private":
            if "archive_before" in args:
                raise ThreadError("joined_private uses before (a thread ID), not archive_before.")
            if "before" in args:query["before"]=_require(args["before"])
        else:
            if "before" in args:
                raise ThreadError("Public/private archives use archive_before (a timestamp).")
            if "archive_before" in args:query["before"]=_timestamp(args["archive_before"])
        source=request("GET",path)
        if (not isinstance(source,dict) or source.get("id")!=channel
                or not is_snowflake(source.get("guild_id"))
                or source.get("type") not in ({0,5,15,16} if mode=="public" else {0})):
            raise ThreadError("Discord did not confirm a compatible thread parent.")
        response=request("GET",path+"/"+routes[mode]+"?"+urlencode(query))
        rows=_page(response,guild=source["guild_id"],parent=channel)
        expected={10,11} if mode=="public" else {12}
        if any(not row["archived"] or row["type"] not in expected for row in rows):
            raise ThreadError("Discord returned incompatible archived threads.")
        if type(response.get("has_more")) is not bool:
            raise ThreadError("Discord did not confirm archive pagination.")
        cursor=None
        if response["has_more"] and not rows:
            raise ThreadError("Discord returned no cursor for the next archive page.")
        if rows and response["has_more"]:
            cursor=rows[-1]["id"] if mode=="joined_private" else _timestamp(rows[-1]["archive_timestamp"])
        return {"success":True,"threads":rows,"has_more":response["has_more"],"next_before":cursor}
    if action=="update_thread":
        body={}
        for key in ("archived","locked","invitable"):
            if key in args:
                if type(args[key]) is not bool:raise ThreadError(f"{key} must be a boolean.")
                body[key]=args[key]
        for key,field in (("name","name"),("auto_archive_duration","auto_archive_duration"),("slowmode_seconds","rate_limit_per_user")):
            if args.get(key) is not None:body[field]=args[key]
        if not body:raise ThreadError("Provide at least one thread field to update.")
        if args.get("dry_run"):
            return {"dry_run":True,"method":"PATCH","path":path,"body":body}
        current=summary(request("GET",path),target=channel)
        if current["archived"] and body.get("archived") is not False:
            raise ThreadError("Archived thread updates require archived: false to reopen it explicitly.")
        if "invitable" in body and current["type"]!=12:
            raise ThreadError("invitable is only supported by private threads.")
        response=request("PATCH",path,body)
        try:
            confirmed=summary(response,target=channel,guild=current["guild_id"],parent=current["parent_id"])
            if confirmed["type"]!=current["type"]:
                raise ThreadError("Unexpected thread type.")
            for key,value in body.items():
                field="slowmode_seconds" if key=="rate_limit_per_user" else key
                if confirmed.get(field)!=value:
                    raise ThreadError("Unexpected thread field.")
        except ThreadError:
            return {"error":"Discord did not confirm the requested thread update. Inspect the thread before retrying.","retry_safe":False}
        return {"success":True,"thread":confirmed}
    if action in MEMBERSHIP:
        user=_require(args.get("user_id")) if action in {"add_thread_member","remove_thread_member"} else "@me"
        method=MEMBERSHIP[action]
        route=path+"/thread-members/"+user
        if args.get("dry_run"):
            return {"dry_run":True,"method":method,"path":route}
        current=summary(request("GET",path),target=channel)
        if current["archived"]:
            raise ThreadError("Thread is archived. Reopen it before changing membership.")
        request(method,route)
        return {"success":True,"channel_id":channel,"user_id":user}
    if action=="list_thread_members":
        summary(request("GET",path),target=channel)
        query={"with_member":"true","limit":args.get("limit") or 50}
        if "after" in args:query["after"]=_require(args["after"])
        rows=request("GET",path+"/thread-members?"+urlencode(query))
        if not isinstance(rows,list):
            raise ThreadError("Discord returned invalid thread members.")
        members=[]
        for row in rows:
            if not isinstance(row,dict) or row.get("id")!=channel or not is_snowflake(row.get("user_id")):
                raise ThreadError("Discord returned an invalid thread member identity.")
            members.append({"user_id":row["user_id"],"join_timestamp":row.get("join_timestamp")})
        return {"success":True,"members":members,"next_after":members[-1]["user_id"] if len(members)==query["limit"] else None}
    raise ThreadError("Unknown thread action.")
