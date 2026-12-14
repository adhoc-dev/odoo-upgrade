from oba.integrity import IntegrityCase
from odoo.tools import SQL
from odoo.tools.sql import column_exists


class TestProducts(IntegrityCase):
    """An upgrade must not remove, archive or unarchive products. Expense products (hr_expense) are
    not counted, nor the products of a module: the module removes or archives them when it no
    longer has them (its demo data, for instance)."""

    message = "La cantidad de productos activos cambió en la actualización"
    TABLE = "product_product"

    def invariant(self, upto):
        # A variant of a module, or of a template of a module
        self.env.cr.execute(
            """
            SELECT p.id
              FROM product_product p
             WHERE p.id <= %s
               AND EXISTS (
                       SELECT 1
                         FROM ir_model_data d
                        WHERE d.module NOT LIKE '\\_\\_%%'
                          AND (   (d.model = 'product.product' AND d.res_id = p.id)
                               OR (d.model = 'product.template' AND d.res_id = p.product_tmpl_id)))
          ORDER BY p.id
            """,
            [upto],
        )
        owned = [row[0] for row in self.env.cr.fetchall()]
        return {"count": self._count(upto, owned), "owned": owned}

    def check(self, value):
        saved, upto = self.saved(value)
        self.assertEqual(saved["count"], self._count(upto, saved["owned"]), self.message)

    def _count(self, upto, owned):
        expense = SQL("")
        if column_exists(self.env.cr, "product_template", "can_be_expensed"):
            expense = SQL("AND t.can_be_expensed IS NOT TRUE")
        self.env.cr.execute(
            SQL(
                """
                SELECT count(*)
                  FROM product_product p
                  JOIN product_template t ON t.id = p.product_tmpl_id
                 WHERE p.active AND p.id <= %s AND NOT p.id = ANY(%s) %s
                """,
                upto,
                owned,
                expense,
            )
        )
        return self.env.cr.fetchone()[0]
