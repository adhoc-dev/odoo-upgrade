import odoo
from oba.integrity import IntegrityCase


class TestForcedFail(IntegrityCase):
    """Throwaway, not to be merged: fails on every upgrade, to see a FAIL reach the request."""

    message = "Invariante de prueba: falla siempre"

    def invariant(self):
        return odoo.release.serie
