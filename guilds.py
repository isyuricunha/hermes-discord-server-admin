"""Read-only guild discovery using the existing authenticated Discord client."""

from .scope import is_snowflake


class GuildError(ValueError):
    """Safe guild discovery diagnostic."""


_PAGE_SIZE = 200
_MAX_PAGES = 10


def _summary(row):
    if (not isinstance(row, dict) or not is_snowflake(row.get("id"))
            or not isinstance(row.get("name"), str)):
        raise GuildError("Discord returned invalid guild metadata.")
    return {key: row[key] for key in (
        "id", "name", "icon", "owner", "permissions",
        "approximate_member_count", "approximate_presence_count",
    ) if key in row}


def list_guilds(args, request, allowed=None):
    if "guild_id" in args or "channel_id" in args:
        raise GuildError("list_guilds does not take a guild or channel ID.")
    after = args.get("after")
    if "after" in args and (not is_snowflake(after) or allowed is not None):
        raise GuildError("Invalid or unavailable guild discovery cursor.")
    guilds = []
    complete = False
    for _ in range(_MAX_PAGES):
        path = f"/users/@me/guilds?limit={_PAGE_SIZE}&with_counts=true"
        if after is not None:
            path += f"&after={after}"
        page = request("GET", path)
        if not isinstance(page, list) or len(page) > _PAGE_SIZE:
            raise GuildError("Discord returned an invalid guild page.")
        rows = [_summary(row) for row in page]
        ids = [int(row["id"]) for row in rows]
        if len(set(ids)) != len(ids) or (after is not None and any(i <= int(after) for i in ids)):
            raise GuildError("Discord guild pagination did not advance.")
        guilds.extend(row for row in rows if allowed is None or row["id"] in allowed)
        if len(page) < _PAGE_SIZE:
            complete = True
            break
        after = str(max(ids))
    result = {"success": True, "guilds": guilds, "count": len(guilds), "complete": complete}
    if not complete and allowed is None:
        result["next_after"] = after
    return result


def get_guild(args, request):
    guild_id = args.get("guild_id")
    if not is_snowflake(guild_id) or "channel_id" in args:
        raise GuildError("get_guild requires a guild ID and no channel ID.")
    row = request("GET", f"/guilds/{guild_id}?with_counts=true")
    summary = _summary(row)
    if summary["id"] != guild_id:
        raise GuildError("Discord did not confirm the requested guild.")
    summary.update({key: row[key] for key in (
        "description", "owner_id", "features", "verification_level", "preferred_locale",
    ) if key in row})
    return {"success": True, "guild": summary}
