from oba.integrity import IntegrityCase
from odoo.tools import SQL
from odoo.tools.sql import column_exists

# Providers listed in the failure; the rest are counted.
SHOWN = 20


class TestPaymentProviderJournals(IntegrityCase):
    """An upgrade must keep the journal of each enabled payment provider, with the inbound
    payment method line of the provider's code if the journal had it."""

    message = "Pasarelas de pago que cambiaron de diario en la actualización"
    TABLE = "payment_provider"

    def invariant(self, upto):
        return [
            [provider_id, journal_id, self._has_inbound_line(journal_id, code)]
            for provider_id, _name, code, journal_id in self._providers(upto)
            if journal_id
        ]

    def check(self, value):
        saved, upto = self.saved(value)
        current = {row[0]: row for row in self._providers(upto)}
        problems = []
        for provider_id, journal_id, had_line in saved:
            if provider_id not in current:
                # Disabled or removed by the upgrade: it no longer posts payments.
                continue
            _id, name, code, new_journal_id = current[provider_id]
            label = "%s (id %s)" % (name, provider_id)
            if not new_journal_id:
                problems.append("%s quedó sin diario" % label)
            elif new_journal_id != journal_id:
                problems.append("%s cambió de diario" % label)
            elif had_line and not self._has_inbound_line(new_journal_id, code):
                problems.append("el diario de %s no tiene la línea de método de pago" % label)
        if problems:
            more = " y %s más" % (len(problems) - SHOWN) if len(problems) > SHOWN else ""
            self.fail("%s: %s%s" % (self.message, "; ".join(problems[:SHOWN]), more))

    def _providers(self, upto):
        if column_exists(self.env.cr, "payment_provider", "state"):
            enabled = SQL("p.state != 'disabled'")
        else:
            # From 20 there is no state: a provider without its module keeps active with code none.
            enabled = SQL("p.active AND p.code != 'none'")
        # journal_id is not stored: Odoo computes it from the provider's payment method lines.
        self.env.cr.execute(
            SQL(
                """
                SELECT p.id, p.name->>'en_US', p.code,
                       (SELECT l.journal_id
                          FROM account_payment_method_line l
                         WHERE l.payment_provider_id = p.id AND l.journal_id IS NOT NULL
                      ORDER BY l.sequence, l.id
                         LIMIT 1)
                  FROM payment_provider p
                 WHERE p.id <= %s AND %s AND p.code != 'custom'
              ORDER BY p.id
                """,
                upto,
                enabled,
            )
        )
        return self.env.cr.fetchall()

    def _has_inbound_line(self, journal_id, code):
        self.env.cr.execute(
            """
            SELECT 1
              FROM account_payment_method_line l
              JOIN account_payment_method m ON m.id = l.payment_method_id
             WHERE l.journal_id = %s AND m.payment_type = 'inbound' AND m.code = %s
            """,
            [journal_id, code],
        )
        return bool(self.env.cr.fetchone())
