from oba.integrity import IntegrityCase
from odoo.tools import SQL
from odoo.tools.sql import column_exists

# Withholdings listed in the failure; the rest are counted.
SHOWN = 20


class TestPaymentWithholdings(IntegrityCase):
    """An upgrade must not leave a posted payment with a withholding in its journal entry and
    without its withholding row. The ones the database already had are not reported: they are
    data of the customer."""

    message = "Pagos con una retención en el asiento y sin su fila de retención después de la actualización"
    TABLE = "account_payment"

    def invariant(self, upto):
        table, withholding, _same_type = self._schema()
        # Only the tax of the row, also with regime_tax_id: from 20 that column is gone, and a
        # payment from 16 that matched by its regime would show up as new in the check.
        match = SQL("pw.tax_id = t.id")
        return sorted({(row[0], row[1]) for row in self._missing(upto, table, withholding, match)})

    def check(self, value):
        saved, upto = self.saved(value)
        table, withholding, same_type = self._schema()
        # Merging a branch into its parent moves the withholding rows to the parent tax and
        # archives the branch one as "[DEPRECATED-<id>] <name>": it is the same tax.
        match = SQL(
            """pw.tax_id = t.id
            OR (t.name->>'en_US' = '[DEPRECATED-' || t.id || '] ' || (at.name->>'en_US')
                AND at.company_id = t.company_id
                AND %s)""",
            same_type,
        )
        if column_exists(self.env.cr, table, "regime_tax_id"):
            match = SQL("%s OR pw.regime_tax_id = t.id OR t.tax_group_id = at.tax_group_id", match)
        before = {tuple(pair) for pair in saved}
        new = [row for row in self._missing(upto, table, withholding, match) if (row[0], row[1]) not in before]
        if new:
            more = " y %s más" % (len(new) - SHOWN) if len(new) > SHOWN else ""
            self.fail(
                "%s: %s%s"
                % (
                    self.message,
                    "; ".join(
                        "pago %s (%s, %s, %s), impuesto %s (id %s), certificado %s, base %s, importe %s"
                        % (row[0], row[2], row[3], row[4], row[5], row[1], row[6], row[7], row[8])
                        for row in new[:SHOWN]
                    ),
                    more,
                )
            )

    def _schema(self):
        """Table of the withholding rows, condition of a withholding tax and of two taxes of
        the same kind. From 20 the localization uses the generic l10n_account_withholding_tax."""
        if column_exists(self.env.cr, "account_tax", "l10n_ar_withholding_payment_type"):
            return (
                "l10n_ar_payment_withholding",
                SQL("t.l10n_ar_withholding_payment_type IS NOT NULL"),
                SQL("at.l10n_ar_withholding_payment_type = t.l10n_ar_withholding_payment_type"),
            )
        return (
            "account_payment_withholding_line",
            SQL("t.is_withholding_tax"),
            SQL("at.type_tax_use = t.type_tax_use"),
        )

    def _missing(self, upto, table, withholding, match):
        # From the tax line of the entry: it has the certificate, base and amount to fix the
        # payment. A zero line (below the minimum) has nothing to recover.
        self.env.cr.execute(
            SQL(
                """
                SELECT ap.id, t.id, ap.name, ap.date, ap.partner_type, t.name->>'en_US',
                       aml.name, aml.tax_base_amount, aml.balance
                  FROM account_payment ap
                  JOIN account_move_line aml ON aml.move_id = ap.move_id
                  JOIN account_tax_repartition_line trl ON trl.id = aml.tax_repartition_line_id
                  JOIN account_tax t ON t.id = trl.tax_id
                 WHERE ap.id <= %(upto)s
                   AND ap.state NOT IN ('draft', 'cancel', 'canceled')
                   AND ap.date >= '2025-01-01'
                   AND %(withholding)s
                   AND aml.balance <> 0
                   AND NOT EXISTS (
                        SELECT 1
                          FROM %(table)s pw
                          JOIN account_tax at ON at.id = pw.tax_id
                         WHERE pw.payment_id = ap.id
                           AND (%(match)s)
                   )
              ORDER BY ap.date, ap.id
                """,
                upto=upto,
                withholding=withholding,
                table=SQL.identifier(table),
                match=match,
            )
        )
        return self.env.cr.fetchall()
