"""Versioned structural snapshots and bounded, stale-checked reconciliation."""
import hashlib
import json
import re
from .admin_common import AdminError, ident, integer, text, resource
from .permissions import PERMISSION_BITS as P, decode_permissions
from .hierarchy import Hierarchy
from .scope import is_snowflake

ACTIONS=frozenset({"export_server_structure","plan_server_structure","apply_server_structure"})
READ=ACTIONS-{"apply_server_structure"}
TYPES={0,2,4,5,13,15,16}
ROLE_FIELDS={"name","permissions","hoist","mentionable"}
CHANNEL_FIELDS={"name","type","parent_id"}
MAX_STEPS=50

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()

def bits(value):
    try:return decode_permissions({"permissions":value})["permissions"]
    except ValueError:raise AdminError("Invalid structural permission bitfield.") from None

def _role(row):
    if not isinstance(row,dict):raise AdminError("Invalid role snapshot.")
    data={"id":ident(row.get("id")),"name":text(row.get("name"),100,"role name"),
          "permissions":bits(row.get("permissions"))}
    for key in ("managed","hoist","mentionable"):
        if type(row.get(key)) is not bool:raise AdminError("Incomplete role metadata.")
        data[key]=row[key]
    data["position"]=integer(row.get("position"),0,1000,"role position")
    # Do not export member assignments, role icons, or integration metadata.
    return data

def _channel(row,guild):
    row=resource(row,guild)
    kind=row.get("type")
    if type(kind) is not int:raise AdminError("Invalid channel type.")
    parent=row.get("parent_id")
    if parent is not None:ident(parent)
    data={"id":row["id"],"name":text(row.get("name"),100,"channel name"),"type":kind,
          "parent_id":parent,"position":integer(row.get("position"),0,10000,"channel position")}
    # Bind plan freshness to all overwrite changes without exporting member IDs.
    overwrites=row.get("permission_overwrites")
    if not isinstance(overwrites,list):raise AdminError("Incomplete channel overwrite metadata.")
    normalized=[]
    seen=set()
    for item in overwrites:
        if not isinstance(item,dict):raise AdminError("Invalid channel overwrite.")
        id_=ident(item.get("id"));kind_=integer(item.get("type"),0,1,"overwrite type")
        allow=bits(item.get("allow"));deny=bits(item.get("deny"))
        if (kind_,id_) in seen or int(allow)&int(deny):raise AdminError("Conflicting channel overwrite metadata.")
        seen.add((kind_,id_));normalized.append([kind_,id_,allow,deny])
    data["overwrite_digest"]=digest(sorted(normalized))
    return data

def snapshot(guild,request):
    roles=request("GET",f"/guilds/{guild}/roles")
    channels=request("GET",f"/guilds/{guild}/channels")
    if not isinstance(roles,list) or not isinstance(channels,list) or len(roles)>1000 or len(channels)>1000:
        raise AdminError("Invalid or oversized structural snapshot.")
    r=sorted((_role(row) for row in roles),key=lambda x:int(x["id"]))
    c=sorted((_channel(row,guild) for row in channels),key=lambda x:int(x["id"]))
    if len({x["id"] for x in r})!=len(r) or len({x["id"] for x in c})!=len(c) or guild not in {x["id"] for x in r}:
        raise AdminError("Invalid structural resource identities.")
    return {"version":1,"guild_id":guild,"roles":r,"channels":c}

def definition(value,guild):
    if not isinstance(value,dict) or set(value)-{"version","guild_id","roles","channels"} or type(value.get("version")) is not int or value["version"]!=1:
        raise AdminError("desired_structure must use version 1 and supported fields.")
    if value.get("guild_id",guild)!=guild:raise AdminError("Structure belongs to another guild.")
    result={}
    new_keys=set()
    for kind,fields,readonly in (("roles",ROLE_FIELDS,{"managed","position"}),("channels",CHANNEL_FIELDS,{"position","overwrite_digest"})):
        rows=value.get(kind,[])
        if not isinstance(rows,list) or len(rows)>1000:raise AdminError("Invalid structural resource list.")
        seen=set();out=[]
        for row in rows:
            if not isinstance(row,dict) or set(row)-fields-readonly-{"id","key"}-({"parent_key"} if kind=="channels" else set()):
                raise AdminError("Unknown structural resource field.")
            existing="id" in row
            if existing==("key" in row):raise AdminError("Each resource needs exactly one existing id or new key.")
            key=ident(row["id"]) if existing else row["key"]
            if not existing and (not isinstance(key,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",key)):
                raise AdminError("Invalid new resource key.")
            if key in seen:raise AdminError("Duplicate structural resource identity.")
            seen.add(key)
            if not existing:
                if key in new_keys:raise AdminError("New resource keys must be globally distinct.")
                new_keys.add(key)
            if not existing and set(row)&readonly:raise AdminError("Read-only fields cannot be supplied for new resources.")
            data=dict(row)
            if "name" in row or not existing:text(row.get("name"),100,"name")
            if kind=="roles":
                for flag in ("hoist","mentionable","managed"):
                    if flag in row and type(row[flag]) is not bool:raise AdminError("Invalid role flag.")
                if "permissions" in row:data["permissions"]=bits(row["permissions"])
                elif not existing:data["permissions"]="0"
            else:
                if "type" in row or not existing:
                    if type(row.get("type")) is not int or (not existing and row["type"] not in TYPES):raise AdminError("Unsupported structural channel type.")
                if "parent_id" in row and "parent_key" in row:raise AdminError("Choose parent_id or parent_key.")
                if row.get("parent_id") is not None:ident(row["parent_id"])
                if "parent_key" in row and not isinstance(row["parent_key"],str):raise AdminError("Invalid parent key.")
            out.append(data)
        result[kind]=sorted(out,key=lambda r:("id" not in r,r.get("id",r.get("key"))))
    return {"version":1,"guild_id":guild,**result}

def plan(current,desired):
    guild=current["guild_id"];steps=[]
    roles={r["id"]:r for r in current["roles"]};channels={r["id"]:r for r in current["channels"]}
    categories={r["key"] for r in desired["channels"] if "key" in r and r["type"]==4}
    new_roles=set();new_channels=set()
    for kind,existing,fields in (("roles",roles,ROLE_FIELDS),("channels",channels,CHANNEL_FIELDS)):
        for row in desired[kind]:
            old=existing.get(row.get("id"))
            new="key" in row
            if not new and old is None:raise AdminError("Existing resource ID is not in the visible snapshot.")
            if not new and any(row[k]!=old.get(k) for k in set(row)-fields-{"id","parent_key"}):
                raise AdminError("Read-only metadata differs; export a fresh snapshot.")
            body={k:v for k,v in row.items() if k in fields and (new or old.get(k)!=v)}
            if kind=="roles":
                if not new and (old["managed"] or old["id"]==guild) and body:raise AdminError("Managed roles and @everyone cannot be modified by a structural plan.")
                if new:
                    if row["name"] in new_roles or any(r["name"]==row["name"] for r in roles.values()):
                        raise AdminError("New role name already exists; use its explicit ID.")
                    new_roles.add(row["name"])
                if "permissions" in body and int(body["permissions"])&~sum(P.values()):
                    raise AdminError("Structural writes cannot set unknown permission bits.")
            else:
                if not new and "type" in body:raise AdminError("Channel type changes are not supported.")
                kind_=row.get("type",old["type"] if old else None)
                if kind_ not in TYPES and (body or "parent_key" in row):
                    raise AdminError("Unsupported structural channel type for a mutation.")
                if "parent_key" in row:
                    if row["parent_key"] not in categories:raise AdminError("Parent key must reference a new category.")
                    body["parent_key"]=row["parent_key"]
                parent=None if "parent_key" in body else body.get("parent_id",old.get("parent_id") if old else None)
                if parent is not None and (parent not in channels or channels[parent]["type"]!=4):
                    raise AdminError("Parent must be an existing visible category.")
                if kind_==4 and (parent is not None or "parent_key" in body):raise AdminError("Categories cannot be nested.")
                if new:
                    # Never guess identity by name; a new duplicate is rejected.
                    if row["name"] in new_channels or any(c["name"]==row["name"] for c in channels.values()):
                        raise AdminError("New channel name already exists; use its explicit ID.")
                    new_channels.add(row["name"])
            if body:
                op=("create_role" if new else "update_role") if kind=="roles" else ("create_category" if new and body["type"]==4 else "create_channel" if new else "update_channel")
                steps.append({"action":op,"kind":kind,"ref":row.get("key",row.get("id")),"body":body})
    steps.sort(key=lambda s:(0 if s["action"]=="create_category" else 1 if s["kind"]=="roles" else 2,s["ref"]))
    if len(steps)>MAX_STEPS:raise AdminError("Plan exceeds 50 changes; split the definition into smaller plans.")
    return steps

def _matches(row,body):
    return all(row.get(k)==v for k,v in body.items())

def _preflight(guild,steps,request,allowed):
    for step in steps:
        if not allowed(step["action"]):raise AdminError("Administrative scope denies a constituent operation.")
    if not steps:return
    bot=request("GET","/users/@me")
    if not isinstance(bot,dict) or bot.get("bot") is not True:raise AdminError("Discord did not confirm bot identity.")
    bot_id=ident(bot.get("id"))
    raw=request("GET",f"/guilds/{guild}/permissions/member/{bot_id}")
    if not isinstance(raw,dict):raise AdminError("Invalid guild permission response.")
    effective=int(bits(raw.get("permissions")))
    def has(raw,flag):return bool(raw&(P["administrator"]|P[flag]))
    hierarchy=None
    for step in steps:
        action=step["action"];body=step["body"]
        if step["kind"]=="roles":
            if not has(effective,"manage_roles"):raise AdminError("Bot lacks Manage Roles.")
            if "permissions" in body and not effective&P["administrator"] and int(body["permissions"])&~effective:
                raise AdminError("Bot cannot grant permissions it does not possess.")
            if action=="update_role":
                if hierarchy is None:hierarchy=Hierarchy(guild,request)
                if not hierarchy.role_info(step["ref"])["editable_by_hierarchy"]:
                    raise AdminError("Role hierarchy blocks a planned change.")
        else:
            targets=[]
            if action=="update_channel":targets.append(step["ref"])
            if body.get("parent_id"):targets.append(body["parent_id"])
            if (action!="update_channel" or ("parent_id" in body and body["parent_id"] is None)) and not has(effective,"manage_channels"):
                raise AdminError("Bot lacks Manage Channels in the guild.")
            for target in dict.fromkeys(targets):
                raw=request("GET",f"/channels/{target}/permissions/member/{bot_id}")
                if not isinstance(raw,dict) or not has(int(bits(raw.get("permissions"))),"manage_channels"):
                    raise AdminError("Bot lacks Manage Channels on a planned resource.")

def execute(action,args,request,allowed):
    guild=ident(args.get("guild_id"))
    if action=="export_server_structure":
        current=snapshot(guild,request)
        return {"success":True,"snapshot":current,"snapshot_id":digest(current),"coverage":"visible_channels_only"}
    desired=definition(args.get("desired_structure"),guild)
    expected=args.get("plan_id")
    if action=="apply_server_structure":
        if not isinstance(expected,str) or not re.fullmatch(r"[0-9a-f]{64}",expected):
            raise AdminError("Provide the plan_id from plan_server_structure.")
        if args.get("dry_run") is True:
            return {"dry_run":True,"composite":True,"guild_id":guild,"plan_id":expected,
                    "requires_live_plan_validation":True,"note":"Use plan_server_structure to obtain the live list of planned changes."}
    current=snapshot(guild,request)
    steps=plan(current,desired)
    plan_id=digest({"snapshot":current,"desired":desired,"steps":steps})
    if action=="plan_server_structure":
        return {"success":True,"plan_id":plan_id,"steps":steps,"coverage":"visible_channels_only",
                "note":"No writes or deletes. Review the plan; permissions are checked on apply."}
    if expected!=plan_id:raise AdminError("Plan is stale or definition changed; generate a new plan.")
    _preflight(guild,steps,request,allowed)
    # Check for changes during preflight as well.
    if steps and digest(snapshot(guild,request))!=digest(current):
        raise AdminError("Server changed during preflight; generate a new plan.")
    completed=[];created={}
    original_channels={row["id"]:row for row in current["channels"]}
    original_roles={row["id"]:row for row in current["roles"]}
    for i,step in enumerate(steps):
        body=dict(step["body"]);ref=step["ref"]
        if "parent_key" in body:body["parent_id"]=created[body.pop("parent_key")]
        new=step["action"].startswith("create")
        path=f"/guilds/{guild}/roles" if step["kind"]=="roles" else f"/guilds/{guild}/channels" if new else f"/channels/{ref}"
        if step["kind"]=="roles" and not new:path+="/"+ref
        try:
            if not new:
                original=(original_roles if step["kind"]=="roles" else original_channels)[ref]
                actual=request("GET",path)
                actual=_role(actual) if step["kind"]=="roles" else _channel(actual,guild)
                if any(actual.get(k)!=v for k,v in original.items() if k!="position"):
                    return {"error":"Target changed during apply; export and replan.","completed":completed,
                            "failed_step":i,"pending_steps":len(steps)-i,"retry_safe":False}
            raw=request("POST" if new else "PATCH",path,body)
            row=_role(raw) if step["kind"]=="roles" else _channel(raw,guild)
            if (not new and row["id"]!=ref) or (new and row["id"] in {r["id"] for r in current[step["kind"]]}|set(created.values())) or not _matches(row,body):
                raise AdminError("Unconfirmed write receipt.")
            if not new and step["kind"]=="channels" and row["overwrite_digest"]!=original_channels[ref]["overwrite_digest"]:
                raise AdminError("Channel permission overwrites changed.")
        except Exception as exc:
            result={"error":"Structural apply stopped; inspect current state before replanning.","completed":completed,
                    "failed_step":i,"pending_steps":len(steps)-i-1,"retry_safe":False}
            status=getattr(exc,"status",None)
            if type(status) is int and 400<=status<=599:result["http_status"]=status
            return result
        if new:created[ref]=row["id"]
        completed.append({"step":i,"action":step["action"],"id":row["id"]})
    if not steps:return {"success":True,"verified":True,"completed":[]}
    try:
        final=snapshot(guild,request)
        for step,receipt in zip(steps,completed):
            body=dict(step["body"])
            if "parent_key" in body:body["parent_id"]=created[body.pop("parent_key")]
            row=next((r for r in final[step["kind"]] if r["id"]==receipt["id"]),None)
            if row is None or not _matches(row,body):raise AdminError("Readback mismatch.")
            if step["action"]=="update_channel" and row["overwrite_digest"]!=original_channels[step["ref"]]["overwrite_digest"]:
                raise AdminError("Channel permission overwrites changed.")
    except Exception:
        return {"error":"Writes returned receipts but final verification failed; inspect current state.","completed":completed,"retry_safe":False}
    return {"success":True,"verified":True,"completed":completed,"snapshot_id":digest(final)}
