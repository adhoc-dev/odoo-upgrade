from oba.integrity import IntegrityCase


class TestPartners(IntegrityCase):
    """An upgrade must not remove partners, active or archived. The partners of a module are not
    counted: the module removes them when it no longer has them (its demo data, for instance)."""

    message = "La cantidad de contactos cambió en la actualización"
    TABLE = "res_partner"

    def invariant(self, upto):
        self.env.cr.execute(
            """
            SELECT DISTINCT res_id
              FROM ir_model_data
             WHERE model = 'res.partner' AND res_id <= %s AND module NOT LIKE '\\_\\_%%'
          ORDER BY res_id
            """,
            [upto],
        )
        owned = [row[0] for row in self.env.cr.fetchall()]
        return {"count": self._count(upto, owned), "owned": owned}

    def check(self, value):
        saved, upto = self.saved(value)
        self.assertEqual(saved["count"], self._count(upto, saved["owned"]), self.message)

    def _count(self, upto, owned):
        self.env.cr.execute("SELECT count(*) FROM res_partner WHERE id <= %s AND NOT id = ANY(%s)", [upto, owned])
        return self.env.cr.fetchone()[0]
