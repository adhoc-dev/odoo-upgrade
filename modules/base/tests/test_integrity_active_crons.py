from oba.integrity import IntegrityCase


class TestActiveCrons(IntegrityCase):
    """An upgrade must not leave off a cron that was on. A cron the upgrade removes does not
    count, nor one it turns on."""

    message = "Crons que estaban activos y quedaron desactivados en la actualización"
    TABLE = "ir_cron"

    def invariant(self, upto):
        self.env.cr.execute("SELECT id FROM ir_cron WHERE active AND id <= %s ORDER BY id", [upto])
        return [cron_id for (cron_id,) in self.env.cr.fetchall()]

    def check(self, value):
        saved, _upto = self.saved(value)
        crons = self.env["ir.cron"].with_context(active_test=False).search(
            [("id", "in", saved), ("active", "=", False)], order="id"
        )
        if crons:
            self.fail("%s: %s" % (self.message, ", ".join("%s (id %s)" % (c.cron_name, c.id) for c in crons)))
