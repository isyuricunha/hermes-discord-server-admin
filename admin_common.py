"""Shared validation for Discord administrative REST actions."""
from .scope import is_snowflake

class AdminError(ValueError):
    """Invalid local input or unverified resource metadata."""

def ident(value):
    if not is_snowflake(value):
        raise AdminError("A valid Discord snowflake string is required.")
    return value

def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise AdminError(f"{label} must be an integer from {low} to {high}.")
    return value

def text(value, maximum, label):
    if not isinstance(value,str) or not value.strip() or len(value)>maximum:
        raise AdminError(f"{label} must contain 1 to {maximum} characters.")
    return value

def ids(value, maximum, minimum=0):
    if not isinstance(value,list) or not minimum<=len(value)<=maximum or not all(is_snowflake(v) for v in value) or len(set(value))!=len(value):
        raise AdminError(f"Provide {minimum} to {maximum} distinct snowflake IDs.")
    return value

def resource(obj,guild,target=None):
    if not isinstance(obj,dict) or obj.get("guild_id")!=guild or not is_snowflake(obj.get("id")) or (target is not None and obj["id"]!=target):
        raise AdminError("Discord did not confirm the expected resource identity.")
    return obj

def preview(method,path,body=None,**extra):
    result={"dry_run":True,"method":method,"path":path,**extra}
    if body is not None:result["body"]=body
    return result

def uncertain():
    return {"error":"Discord did not confirm the requested change. Inspect current state before retrying.","retry_safe":False}
