from oba.integrity import IntegrityCase
from odoo.tools import SQL
from odoo.tools.sql import column_exists


class TestProducts(IntegrityCase):
    """An upgrade must not remove, archive or unarchive products. Expense products (hr_expense) are
    not counted."""

    message = "La cantidad de productos activos cambió en la actualización"
    TABLE = "product_product"

    def invariant(self, upto):
        expense = SQL("")
        if column_exists(self.env.cr, "product_template", "can_be_expensed"):
            expense = SQL("AND t.can_be_expensed IS NOT TRUE")
        self.env.cr.execute(
            SQL(
                """
                SELECT count(*)
                  FROM product_product p
                  JOIN product_template t ON t.id = p.product_tmpl_id
                 WHERE p.active AND p.id <= %s %s
                """,
                upto,
                expense,
            )
        )
        return self.env.cr.fetchone()[0]
