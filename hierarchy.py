
"""Read Discord role hierarchy and report operation-specific constraints."""

from .scope import is_snowflake
from .permissions import PERMISSION_BITS, decode_permissions


class HierarchyError(ValueError):
    """Discord did not provide a consistent hierarchy snapshot."""


class HierarchyBlocked(HierarchyError):
    """A confirmed hierarchy constraint blocks a mutation."""


ROLE_MUTATIONS = frozenset({"update_role", "delete_role", "assign_role", "remove_role", "reorder_roles"})
MEMBER_MUTATIONS = frozenset({"update_member", "kick_member", "ban_member"})
PREFLIGHT_ACTIONS = ROLE_MUTATIONS | MEMBER_MUTATIONS


class Hierarchy:
    def __init__(self, guild_id, request):
        self.guild_id = guild_id
        self.request = request
        identity = request("GET", "/users/@me")
        if not isinstance(identity, dict) or not is_snowflake(identity.get("id")):
            raise HierarchyError("Discord did not confirm the current bot identity.")
        self.bot_id = identity["id"]
        guild = request("GET", f"/guilds/{guild_id}")
        if not isinstance(guild, dict) or guild.get("id") != guild_id or not is_snowflake(guild.get("owner_id")):
            raise HierarchyError("Discord did not confirm the guild identity.")
        self.owner_id = guild["owner_id"]
        roles = guild.get("roles")
        if not isinstance(roles, list):
            raise HierarchyError("Discord did not return guild roles.")
        self.roles = {}
        for role in roles:
            if (not isinstance(role, dict) or not is_snowflake(role.get("id"))
                    or type(role.get("position")) is not int or role["position"] < 0
                    or type(role.get("managed")) is not bool or role["id"] in self.roles):
                raise HierarchyError("Discord returned invalid guild role metadata.")
            try:
                bits = int(decode_permissions(role)["permissions"])
            except ValueError:
                raise HierarchyError("Discord returned an invalid role permission bitfield.") from None
            self.roles[role["id"]] = {**role, "bits": bits}
        if guild_id not in self.roles:
            raise HierarchyError("Discord did not return the default guild role.")
        self.bot = self.member(self.bot_id)

    def rank(self, role):
        # @everyone is always the lowest role; for equal positions older IDs rank higher.
        return (role["id"] != self.guild_id, role["position"], -int(role["id"]))

    def member(self, user_id):
        obj = self.request("GET", f"/guilds/{self.guild_id}/members/{user_id}")
        if not isinstance(obj, dict) or not isinstance(obj.get("user"), dict) or obj["user"].get("id") != user_id:
            raise HierarchyError("Discord did not confirm the member identity.")
        ids = obj.get("roles")
        if not isinstance(ids, list) or not all(is_snowflake(i) and i in self.roles for i in ids):
            raise HierarchyError("Discord returned incomplete member role metadata.")
        roles = [self.roles[i] for i in {self.guild_id, *ids}]
        highest = max(roles, key=self.rank)
        bits = 0
        for role in roles:
            bits |= role["bits"]
        return {"id": user_id, "highest": highest,
                "administrator": user_id == self.owner_id or bool(bits & PERMISSION_BITS["administrator"])}

    def above(self, role):
        return self.bot_id == self.owner_id or self.rank(self.bot["highest"]) > self.rank(role)

    @staticmethod
    def summary(role):
        return {"id":role["id"], "position":role["position"], "managed":role["managed"]}

    def role_info(self, role_id):
        if role_id not in self.roles:
            raise HierarchyError("The target role is not present in this guild.")
        role = self.roles[role_id]
        default = role_id == self.guild_id
        lower = self.above(role)
        mutable = lower and not role["managed"]
        return {**self.summary(role), "is_everyone":default, "below_bot":lower,
                "editable_by_hierarchy":mutable,
                "assignable_by_hierarchy":mutable and not default,
                "deletable_by_hierarchy":mutable and not default}

    def member_info(self, user_id):
        member = self.bot if user_id == self.bot_id else self.member(user_id)
        eligible = user_id not in (self.owner_id, self.bot_id) and self.above(member["highest"])
        return {"id":user_id, "highest_role":self.summary(member["highest"]),
                "is_owner":user_id == self.owner_id, "administrator":member["administrator"],
                "moderatable_by_hierarchy":eligible,
                "timeout_eligible_by_hierarchy":eligible and not member["administrator"]}

    def inspect(self, role_id=None, user_id=None):
        result = {"guild_id":self.guild_id, "source":"discord_api",
                  "bot":{"id":self.bot_id, "highest_role":self.summary(self.bot["highest"]),
                         "administrator":self.bot["administrator"], "is_owner":self.bot_id == self.owner_id},
                  "limitations":"Hierarchy eligibility is not permission or execution authorization. Discord remains authoritative; roles can change between requests."}
        if role_id is not None:
            result["role"] = self.role_info(role_id)
        if user_id is not None:
            result["member"] = self.member_info(user_id)
        return result

    def check(self, action, args, body=None, *, nonmember_ban=None):
        if action in ROLE_MUTATIONS:
            if action == "reorder_roles":
                for entry in args["positions"]:
                    role = self.role_info(entry["id"])
                    if not role["assignable_by_hierarchy"]:
                        raise HierarchyBlocked("The role cannot be reordered within the bot's hierarchy.")
                    if self.bot_id != self.owner_id and entry["position"] > self.bot["highest"]["position"]:
                        raise HierarchyBlocked("Requested role position is above the bot's highest role.")
            else:
                role = self.role_info(args["role_id"])
                field = "editable_by_hierarchy" if action == "update_role" else "assignable_by_hierarchy"
                if not role[field]:
                    raise HierarchyBlocked("The target role is managed, protected, or not below the bot's highest role.")
        elif action in MEMBER_MUTATIONS:
            user_id = args["user_id"]
            if user_id == self.owner_id:
                raise HierarchyBlocked("The guild owner cannot be moderated.")
            if user_id == self.bot_id:
                if action == "update_member" and isinstance(body, dict) and set(body) == {"nick"}:
                    return
                raise HierarchyBlocked("The bot cannot moderate itself.")
            try:
                member = self.member_info(user_id)
            except Exception as exc:
                if action == "ban_member" and nonmember_ban is not None and nonmember_ban(exc):
                    return
                raise
            timeout = action == "update_member" and isinstance(body, dict) and "communication_disabled_until" in body
            field = "timeout_eligible_by_hierarchy" if timeout else "moderatable_by_hierarchy"
            if not member[field]:
                raise HierarchyBlocked("The target member is not eligible under Discord's role hierarchy or timeout rules.")
