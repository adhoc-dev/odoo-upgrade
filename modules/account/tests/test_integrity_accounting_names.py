import hashlib

from oba.integrity import IntegrityCase
from odoo.tools import SQL

TABLES = ("account_account", "account_journal", "account_payment_term")
# Records listed in the failure; the rest are counted.
SHOWN = 20


class TestAccountingNames(IntegrityCase):
    """An upgrade must keep the names users see on accounts, journals and payment terms: the
    name in the language of most internal users, before and after (es_AR turns into es_419)."""

    message = "Cuentas, diarios o plazos de pago que cambiaron de nombre en la actualización"

    def invariant(self):
        # A short hash per id: the value travels in the database.
        lang = self._main_lang()
        return {table: [[rec_id, digest] for rec_id, _name, digest in self._names(table, lang)] for table in TABLES}

    def check(self, value):
        lang = self._main_lang()
        changed = []
        for table in TABLES:
            saved = dict(value[table])
            changed += [
                "%s %s: %s" % (table, rec_id, name)
                for rec_id, name, digest in self._names(table, lang)
                if rec_id in saved and saved[rec_id] != digest
            ]
        if changed:
            more = " y %s más" % (len(changed) - SHOWN) if len(changed) > SHOWN else ""
            self.fail("%s (%s ahora): %s%s" % (self.message, lang, "; ".join(changed[:SHOWN]), more))

    def _main_lang(self):
        self.env.cr.execute(
            """
            SELECT p.lang
              FROM res_users u
              JOIN res_partner p ON p.id = u.partner_id
             WHERE u.active AND u.share IS NOT TRUE AND p.lang IS NOT NULL
          GROUP BY p.lang
          ORDER BY count(*) DESC, p.lang
             LIMIT 1
            """
        )
        row = self.env.cr.fetchone()
        return row[0] if row else "en_US"

    def _names(self, table, lang):
        # The fallback of Odoo: the language, then en_US.
        self.env.cr.execute(
            SQL(
                "SELECT id, COALESCE(NULLIF(name->>%s, ''), name->>'en_US') FROM %s ORDER BY id",
                lang,
                SQL.identifier(table),
            )
        )
        return [
            (rec_id, name, hashlib.md5((name or "").encode()).hexdigest()[:8])
            for rec_id, name in self.env.cr.fetchall()
        ]
