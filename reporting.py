"""Bounded, read-only Discord guild reports. No history or member enumeration."""
from collections import Counter
from datetime import datetime, timezone
from .admin_common import AdminError, ident, integer, ids, resource
from .permissions import PERMISSION_BITS as P, decode_permissions
from .scope import is_snowflake

ACTIONS=frozenset({"audit_server_security","analyze_server"})
RISKY=("administrator","manage_guild","manage_roles","manage_channels","manage_webhooks",
       "ban_members","kick_members","moderate_members","manage_messages","manage_threads","mention_everyone")
CHANNEL_RISK=("manage_channels","manage_roles","manage_webhooks","manage_messages","manage_threads","mention_everyone")
ACTIVITY_TYPES=frozenset({0,5,15,16})
EPOCH=1420070400000

def _bits(raw):
    try:return int(decode_permissions({"permissions":raw})["permissions"])
    except ValueError:raise AdminError("Invalid permission metadata.") from None

def _count(value):
    return value if type(value) is int and value>=0 else None

def _snapshot(guild,request):
    base=f"/guilds/{guild}"
    info=request("GET",base+"?with_counts=true")
    if not isinstance(info,dict) or info.get("id")!=guild:raise AdminError("Discord did not confirm guild identity.")
    rows=info.get("roles")
    if not isinstance(rows,list):raise AdminError("Discord did not return guild roles.")
    roles={}
    for row in rows:
        if not isinstance(row,dict):raise AdminError("Invalid role metadata.")
        id_=ident(row.get("id"))
        if id_ in roles:raise AdminError("Duplicate role identity.")
        roles[id_]={**row,"bits":_bits(row.get("permissions"))}
    if guild not in roles:raise AdminError("Discord did not return @everyone.")
    rows=request("GET",base+"/channels")
    if not isinstance(rows,list):raise AdminError("Invalid channel collection.")
    channels={}
    for row in rows:
        row=resource(row,guild)
        if row["id"] in channels or type(row.get("type")) is not int:raise AdminError("Invalid channel metadata.")
        channels[row["id"]]=row
    return info,roles,channels

def _optional(request,path,recoverable):
    try:return request("GET",path),True
    except Exception as exc:
        if recoverable(exc):return None,False
        raise

def _everyone_bits(channel,guild,base):
    if base & P["administrator"]:return base
    overwrites=channel.get("permission_overwrites")
    if not isinstance(overwrites,list):return None
    matches=[]
    seen=set()
    for row in overwrites:
        if not isinstance(row,dict) or not is_snowflake(row.get("id")) or type(row.get("type")) is not int or row["type"] not in (0,1):
            return None
        key=(row["type"],row["id"])
        if key in seen:return None
        seen.add(key)
        try:
            if _bits(row.get("allow")) & _bits(row.get("deny")):return None
        except AdminError:return None
        if row["id"]==guild and row["type"]==0:matches.append(row)
    if len(matches)>1:return None
    if not matches:return base
    try:
        allow=_bits(matches[0].get("allow"));deny=_bits(matches[0].get("deny"))
    except AdminError:return None
    if allow&deny:return None
    return (base&~deny)|allow

def _visible(bits):
    if bits is None:return None
    return bool(bits&(P["administrator"]|P["view_channel"]))

def _audit(guild,info,roles,channels,request,recoverable,expected,limit):
    findings=[]
    def finding(code,severity,id_,recommendation,**evidence):
        findings.append({"code":code,"severity":severity,"resource_id":id_,
                         "recommendation":recommendation,**evidence})
    for id_,row in roles.items():
        names=[name for name in RISKY if row["bits"]&P[name]]
        if names:
            finding("everyone_privileged" if id_==guild else "privileged_role",
                    "high" if id_==guild else "review",id_,
                    "Review whether these grants are necessary; managed roles may require integration changes.",
                    permissions=names,managed=row.get("managed") is True)
    base=roles[guild]["bits"]
    bits={id_:_everyone_bits(ch,guild,base) for id_,ch in channels.items()}
    visibility={id_:_visible(b) for id_,b in bits.items()}
    for id_,ch in channels.items():
        value=bits[id_]
        if value is not None and visibility[id_] and not base&P["administrator"]:
            added=[name for name in CHANNEL_RISK if value&P[name] and not base&P[name]]
            if added:
                finding("everyone_channel_privileged","high",id_,"Review the default role's channel overwrite.",permissions=added)
        parent=ch.get("parent_id")
        if visibility[id_] is True and isinstance(parent,str) and visibility.get(parent) is False and channels[parent]["type"]==4:
            finding("category_visibility_mismatch","review",id_,
                    "Check whether this child is intentionally visible to the default role.",parent_id=parent)
    for id_ in expected:
        if visibility.get(id_) is True:
            finding("expected_private_visible","high",id_,"Review default-role visibility against the stated privacy requirement.")
    unverified=[id_ for id_ in expected if visibility.get(id_) is None]
    for field,code,recommendation in (
        ("verification_level","verification_disabled","Review server verification requirements."),
        ("mfa_level","moderator_mfa_disabled","Consider requiring two-factor authentication for moderation."),
        ("explicit_content_filter","content_filter_disabled","Review the server's explicit-media filter."),
    ):
        if type(info.get(field)) is int and info[field]==0: finding(code,"review",guild,recommendation)
    raw,available=_optional(request,f"/guilds/{guild}/webhooks",recoverable)
    count=None
    webhook_unknown=False
    if available:
        if not isinstance(raw,list):raise AdminError("Invalid webhook listing.")
        count=len(raw)
        seen=set()
        for row in raw:
            row=resource(row,guild)
            id_=row["id"]
            if id_ in seen:raise AdminError("Duplicate webhook identity.")
            seen.add(id_)
            ch=row.get("channel_id")
            if not is_snowflake(ch) or type(row.get("type")) is not int:
                webhook_unknown=True;continue
            # Never return names, raw objects, tokens, URLs or creator details.
            if row["type"]==1:
                finding("incoming_webhook","review",id_,"Review whether this incoming webhook is still needed; keep its URL secret.",channel_id=ch)
    unknown_channels=sum(v is None for v in visibility.values())
    unknown_settings=[field for field in ("verification_level","mfa_level","explicit_content_filter") if type(info.get(field)) is not int]
    findings.sort(key=lambda x:(x["severity"]!="high",x["code"],int(x["resource_id"])))
    return {"success":True,"complete":available and not webhook_unknown and not unverified and not unknown_channels and not unknown_settings,
            "guild_id":guild,"findings":findings[:limit],"findings_truncated":len(findings)>limit,
            "finding_counts":dict(Counter(f["severity"] for f in findings)),
            "webhook_count":count,"unverified_private_channel_ids":unverified,
            "unknown_visibility_count":unknown_channels,"unknown_settings":unknown_settings,
            "coverage":{"channels":"bot_visible_only","roles":"guild_roles",
                        "webhooks":"available" if available and not webhook_unknown else "partial" if available else "unavailable"},
            "limitations":"Findings are review signals, not proof of compromise. Complete refers to returned metadata, not full guild coverage. Default-role visibility excludes additional member roles and member overwrites. Category differences can be intentional. Hidden channels and threads are not enumerated."}

def _analytics(guild,info,roles,channels,request,recoverable,days,limit):
    now=datetime.now(timezone.utc)
    activity=[];counts=Counter({"recent":0,"older":0,"no_last_id":0,"unknown":0})
    for id_,ch in channels.items():
        if ch["type"] not in ACTIVITY_TYPES:continue
        value=ch.get("last_message_id")
        stamp=None
        if "last_message_id" in ch and value is None:state="no_last_id"
        elif is_snowflake(value):
            try:
                candidate=datetime.fromtimestamp(((int(value)>>22)+EPOCH)/1000,timezone.utc)
                if candidate>now:state="unknown"
                else:
                    stamp=candidate
                    state="older" if (now-stamp).total_seconds()>=days*86400 else "recent"
            except (ValueError,OverflowError,OSError):state="unknown"
        else:state="unknown"
        counts[state]+=1
        activity.append({"channel_id":id_,"type":ch["type"],"activity":state,
                         "last_activity_hint":stamp.isoformat() if stamp else None})
    order={"older":0,"no_last_id":1,"unknown":2,"recent":3}
    activity.sort(key=lambda x:(order[x["activity"]],x["last_activity_hint"] or "",int(x["channel_id"])))
    raw,available=_optional(request,f"/guilds/{guild}/roles/member-counts",recoverable)
    distribution=None;missing=0;extra=0
    if available:
        if not isinstance(raw,dict) or any(not is_snowflake(k) or _count(v) is None for k,v in raw.items()):
            raise AdminError("Invalid role member counts.")
        distribution=[{"role_id":id_,"member_count":raw.get(id_)} for id_ in roles if id_!=guild]
        missing=sum(row["member_count"] is None for row in distribution)
        extra=len(set(raw)-set(roles))
        distribution.sort(key=lambda x:(x["member_count"] is None,-(x["member_count"] or 0),int(x["role_id"])))
    members=_count(info.get("approximate_member_count"));online=_count(info.get("approximate_presence_count"))
    return {"success":True,"complete":available and not missing and not extra and not counts["unknown"] and members is not None and online is not None,
            "guild_id":guild,"as_of":now.isoformat(),"approximate_members":members,"approximate_online":online,
            "channel_counts":dict(Counter(str(c["type"]) for c in channels.values())),
            "activity_basis":"last_message_or_post_id","inactive_days":days,"activity_counts":dict(counts),
            "channels":activity[:limit],"channels_truncated":len(activity)>limit,
            "role_distribution":distribution[:limit] if distribution is not None else None,
            "roles_truncated":distribution is not None and len(distribution)>limit,
            "missing_role_counts":missing if available else None,"unmatched_role_counts":extra if available else None,
            "coverage":{"channels":"bot_visible_only","role_counts":"available" if available and not missing and not extra else "partial" if available else "unavailable"},
            "limitations":"Complete refers to returned metadata, not full guild coverage. Last IDs are activity hints and may reference deleted messages or posts. No last ID is not proof of inactivity. Voice activity, replies within threads, message volume and historical trends are not measured. Member/presence counts are approximate; role counts overlap."}

def execute(action,args,request,recoverable):
    guild=ident(args.get("guild_id"))
    limit=integer(args.get("report_limit",100),1,200,"report_limit")
    expected=ids(args.get("private_channel_ids",[]),100) if action=="audit_server_security" else []
    days=integer(args.get("inactive_days",30),1,365,"inactive_days") if action=="analyze_server" else 30
    info,roles,channels=_snapshot(guild,request)
    if action=="audit_server_security":return _audit(guild,info,roles,channels,request,recoverable,expected,limit)
    return _analytics(guild,info,roles,channels,request,recoverable,days,limit)
