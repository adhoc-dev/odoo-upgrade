from oba.integrity import IntegrityCase
from odoo.tools import SQL
from odoo.tools.sql import column_exists

# Withholdings listed in the failure; the rest are counted.
SHOWN = 20


class TestPaymentWithholdings(IntegrityCase):
    """An upgrade must not leave a posted payment with a withholding in its journal entry and
    without its l10n_ar_payment_withholding row. The ones the database already had are not
    reported: they are data of the customer."""

    message = "Pagos con una retención en el asiento y sin su fila de retención después de la actualización"
    TABLE = "account_payment"

    def invariant(self, upto):
        match = SQL("pw.tax_id = t.id")
        if column_exists(self.env.cr, "l10n_ar_payment_withholding", "regime_tax_id"):
            # l10n_ar_tax_backward_compatibility: payments from 16 keep the tax of the regime.
            match = SQL("%s OR pw.regime_tax_id = t.id", match)
        return sorted({(row[0], row[1]) for row in self._missing(upto, match)})

    def check(self, value):
        saved, upto = self.saved(value)
        # Merging a branch into its parent moves the withholding rows to the parent tax and
        # archives the branch one as "[DEPRECATED-<id>] <name>": it is the same tax.
        match = SQL(
            """pw.tax_id = t.id
            OR (t.name->>'en_US' = '[DEPRECATED-' || t.id || '] ' || (at.name->>'en_US')
                AND at.company_id = t.company_id
                AND at.l10n_ar_withholding_payment_type = t.l10n_ar_withholding_payment_type)"""
        )
        if column_exists(self.env.cr, "l10n_ar_payment_withholding", "regime_tax_id"):
            match = SQL("%s OR pw.regime_tax_id = t.id OR t.tax_group_id = at.tax_group_id", match)
        before = {tuple(pair) for pair in saved}
        new = [row for row in self._missing(upto, match) if (row[0], row[1]) not in before]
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

    def _missing(self, upto, match):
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
                   AND ap.state NOT IN ('draft', 'cancel')
                   AND ap.date >= '2025-01-01'
                   AND t.l10n_ar_withholding_payment_type IS NOT NULL
                   AND aml.balance <> 0
                   AND NOT EXISTS (
                        SELECT 1
                          FROM l10n_ar_payment_withholding pw
                          JOIN account_tax at ON at.id = pw.tax_id
                         WHERE pw.payment_id = ap.id
                           AND (%(match)s)
                   )
              ORDER BY ap.date, ap.id
                """,
                upto=upto,
                match=match,
            )
        )
        return self.env.cr.fetchall()
