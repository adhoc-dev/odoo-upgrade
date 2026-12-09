from oba.integrity import IntegrityCase


class TestPurchaseOrders(IntegrityCase):
    """An upgrade must not remove purchase orders."""

    message = "La cantidad de compras cambió en la actualización"
    TABLE = "purchase_order"

    def invariant(self, upto):
        self.env.cr.execute("SELECT count(*) FROM purchase_order WHERE id <= %s", [upto])
        return self.env.cr.fetchone()[0]
