from oba.integrity import IntegrityCase


class TestActiveInternalUsers(IntegrityCase):
    """An upgrade must not activate or archive internal users."""

    message = "La cantidad de usuarios internos activos cambió en la actualización"
    TABLE = "res_users"

    def invariant(self, upto):
        self.env.cr.execute("SELECT count(*) FROM res_users WHERE active AND NOT share AND id <= %s", [upto])
        return self.env.cr.fetchone()[0]
