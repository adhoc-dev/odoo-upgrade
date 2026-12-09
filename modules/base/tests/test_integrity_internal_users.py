from oba.integrity import IntegrityCase

# Users listed per group in the failure; the rest are counted.
SHOWN = 20


class TestInternalUsers(IntegrityCase):
    """An upgrade must keep the active internal users: none removed, archived, turned into
    portal or made an active internal user."""

    message = "Usuarios internos que cambiaron en la actualización"
    TABLE = "res_users"

    def invariant(self, upto):
        self.env.cr.execute(
            "SELECT id FROM res_users WHERE active AND NOT share AND id <= %s ORDER BY id", [upto]
        )
        return [user_id for (user_id,) in self.env.cr.fetchall()]

    def check(self, value):
        saved, upto = self.saved(value)
        current = self.convert_check(self.invariant(upto))
        if saved == current:
            return
        gone = sorted(set(saved) - set(current))
        self.env.cr.execute("SELECT id, login, active FROM res_users WHERE id = ANY(%s)", [gone])
        found = {user_id: (login, active) for user_id, login, active in self.env.cr.fetchall()}
        groups = {"eliminados": [], "archivados": [], "pasaron a portal": []}
        for user_id in gone:
            if user_id not in found:
                groups["eliminados"].append("id %s" % user_id)
                continue
            login, active = found[user_id]
            # Still active but out of the invariant: it is a portal user now.
            groups["pasaron a portal" if active else "archivados"].append("%s (id %s)" % (login, user_id))
        groups["pasaron a internos activos"] = ["id %s" % user_id for user_id in sorted(set(current) - set(saved))]
        parts = []
        for title, users in groups.items():
            if users:
                more = " y %s más" % (len(users) - SHOWN) if len(users) > SHOWN else ""
                parts.append("%s: %s%s" % (title, ", ".join(users[:SHOWN]), more))
        self.fail("%s: %s" % (self.message, "; ".join(parts)))
