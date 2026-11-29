"""Bounded ban administration, message reactions and explicit bulk deletion."""
import re
import time
from urllib.parse import quote, urlencode
from .admin_common import AdminError, ident, integer, ids, preview, uncertain
from .scope import is_snowflake

GUILD_ACTIONS=frozenset({"list_bans","get_ban","unban_member"})
GUILD_READ=frozenset({"list_bans","get_ban"})
CHANNEL_ACTIONS=frozenset({"add_reaction","remove_own_reaction","remove_user_reaction",
                          "list_reaction_users","bulk_delete_messages"})
CHANNEL_READ=frozenset({"list_reaction_users"})

def _ban(row,target=None):
    if not isinstance(row,dict) or not isinstance(row.get("user"),dict):
        raise AdminError("Invalid ban metadata.")
    user=row["user"];id_=ident(user.get("id"))
    if target is not None and id_!=target:raise AdminError("Discord did not confirm the ban identity.")
    return {"user_id":id_,"username":user.get("username"),"reason":row.get("reason")}

def _page(args,limit_default=50,extra=None):
    limit=integer(args.get("limit",limit_default),1,100,"limit")
    query={"limit":limit,**(extra or {})}
    if "before" in args and "after" in args:raise AdminError("Use either before or after.")
    for key in ("before","after"):
        if key in args:query[key]=ident(args[key])
    return query

def _rows(rows,limit):
    if not isinstance(rows,list) or len(rows)>limit:raise AdminError("Invalid Discord page.")
    return rows

def _cursors(rows,limit):
    return {"next_after":rows[-1]["user_id"] if len(rows)==limit else None,
            "next_before":rows[0]["user_id"] if len(rows)==limit else None}

def guild_execute(action,args,request):
    guild=ident(args.get("guild_id"));path=f"/guilds/{guild}/bans"
    if action=="list_bans":
        query=_page(args)
        rows=[_ban(row) for row in _rows(request("GET",path+"?"+urlencode(query)),query["limit"])]
        return {"success":True,"bans":rows,**_cursors(rows,query["limit"])}
    user=ident(args.get("user_id"));path+="/"+user
    if action=="get_ban":return {"success":True,"ban":_ban(request("GET",path),user)}
    if args.get("dry_run"):return preview("DELETE",path)
    if request("DELETE",path) is not None:return uncertain()
    return {"success":True,"user_id":user}

def _emoji(value):
    if not isinstance(value,str) or not value or len(value)>128:
        raise AdminError("emoji must be a Unicode emoji or custom name:id.")
    if ":" in value:
        name,sep,id_=value.partition(":")
        if not re.fullmatch(r"[A-Za-z0-9_]{2,32}",name) or not is_snowflake(id_):
            raise AdminError("Custom emoji must use name:id.")
    elif not any(ord(c)>127 for c in value) or any(c.isspace() or ord(c)<32 or ord(c)==127 or c in "/\\\\?#%" for c in value):
        raise AdminError("Invalid Unicode emoji.")
    return quote(value,safe="")

def channel_execute(action,args,request,allowed):
    channel=ident(args.get("channel_id"));path=f"/channels/{channel}"
    dry=args.get("dry_run") is True
    if action=="bulk_delete_messages":
        messages=ids(args.get("message_ids"),100,2)
        now=time.time()*1000
        for id_ in messages:
            created=(int(id_)>>22)+1420070400000
            if created<=now-14*86400000 or created>now+60000:
                raise AdminError("Bulk deletion requires messages less than 14 days old, not future IDs.")
        route=path+"/messages/bulk-delete"
        body={"messages":messages}
        if dry:return preview("POST",route,body)
        if not allowed():raise AdminError("bulk_delete_messages requires explicit opt-in in discord_server_admin.destructive_actions.")
        source=request("GET",path)
        if not isinstance(source,dict) or source.get("id")!=channel or not is_snowflake(source.get("guild_id")) or source.get("type") not in (0,2,5,10,11,12,13):
            raise AdminError("Discord did not confirm an eligible guild message channel.")
        if request("POST",route,body) is not None:return uncertain()
        return {"success":True,"submitted_message_ids":messages,
                "note":"Discord accepted the request; individual message existence is not confirmed."}
    message=ident(args.get("message_id"))
    route=path+f"/messages/{message}/reactions/"+_emoji(args.get("emoji"))
    if action=="list_reaction_users":
        if "before" in args:raise AdminError("Reaction users support after only.")
        query=_page(args,25,{"type":integer(args.get("reaction_type",0),0,1,"reaction_type")})
        users=[]
        for row in _rows(request("GET",route+"?"+urlencode(query)),query["limit"]):
            if not isinstance(row,dict):raise AdminError("Invalid reaction user metadata.")
            users.append({"user_id":ident(row.get("id"))})
        return {"success":True,"users":users,"next_after":users[-1]["user_id"] if len(users)==query["limit"] else None}
    user=ident(args.get("user_id")) if action=="remove_user_reaction" else "@me"
    route+="/"+user
    method="PUT" if action=="add_reaction" else "DELETE"
    if dry:return preview(method,route)
    if request(method,route) is not None:return uncertain()
    return {"success":True,"channel_id":channel,"message_id":message}
