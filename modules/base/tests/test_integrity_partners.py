from oba.integrity import IntegrityCase


class TestPartners(IntegrityCase):
    """An upgrade must not remove partners, active or archived."""

    message = "La cantidad de contactos cambió en la actualización"
    TABLE = "res_partner"

    def invariant(self, upto):
        self.env.cr.execute("SELECT count(*) FROM res_partner WHERE id <= %s", [upto])
        return self.env.cr.fetchone()[0]
