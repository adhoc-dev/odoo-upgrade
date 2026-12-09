from oba.integrity import IntegrityCase


class TestRepairOrders(IntegrityCase):
    """An upgrade must not remove repair orders, nor open, finish or cancel them."""

    message = "Las órdenes de reparación abiertas, terminadas o canceladas cambiaron en la actualización"
    TABLE = "repair_order"

    def invariant(self, upto):
        # 20 drops 'under_repair': every state but done and cancel counts as open.
        self.env.cr.execute(
            """
            SELECT count(*) FILTER (WHERE state NOT IN ('done', 'cancel')),
                   count(*) FILTER (WHERE state = 'done'),
                   count(*) FILTER (WHERE state = 'cancel')
              FROM repair_order
             WHERE id <= %s
            """,
            [upto],
        )
        return dict(zip(("open", "done", "cancel"), self.env.cr.fetchone()))
