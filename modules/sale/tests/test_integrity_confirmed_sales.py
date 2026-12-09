from oba.integrity import IntegrityCase


class TestConfirmedSales(IntegrityCase):
    """An upgrade must not change the confirmed sales of any company."""

    message = "Las ventas confirmadas cambiaron en la actualización"
    TABLE = "sale_order"

    def invariant(self, upto):
        # Aggregates only: the value travels in the database and has to stay small.
        # Up to 16 a locked order is 'done', and 17 turns it into a locked 'sale'.
        self.env.cr.execute(
            """
            SELECT company_id, count(*), round(sum(amount_total), 2)::text
              FROM sale_order
             WHERE state IN ('sale', 'done') AND id <= %s
          GROUP BY company_id
          ORDER BY company_id
            """,
            [upto],
        )
        return [list(row) for row in self.env.cr.fetchall()]
