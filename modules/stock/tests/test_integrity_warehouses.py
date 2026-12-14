from oba.integrity import IntegrityCase


class TestWarehouses(IntegrityCase):
    """An upgrade must not remove, archive or unarchive warehouses."""

    message = "Los almacenes activos o archivados cambiaron en la actualización"
    TABLE = "stock_warehouse"

    def invariant(self, upto):
        self.env.cr.execute(
            """
            SELECT count(*) FILTER (WHERE active),
                   count(*) FILTER (WHERE active IS NOT TRUE)
              FROM stock_warehouse
             WHERE id <= %s
            """,
            [upto],
        )
        return dict(zip(("active", "archived"), self.env.cr.fetchone()))
