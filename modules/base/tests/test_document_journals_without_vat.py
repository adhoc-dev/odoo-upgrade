"""end-250-check_document_journals_without_vat.py, case by case.

The tests create and drop their own Postgres database with the tables the script touches,
and patch the running Odoo version, so they need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/base/tests/test_document_journals_without_vat.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_document_journals_without_vat_test")
SCRIPT = os.path.join(REPO, "modules", "base", "0.0.0", "end-250-check_document_journals_without_vat.py")

try:
    import odoo.upgrade  # noqa: E402
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: E402

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402
from odoo import release  # noqa: E402

from oba.customer_note import TABLE as NOTES  # noqa: E402
from oba.output import TABLE as OUTPUT  # noqa: E402
from oba.request_context import PARAMETER  # noqa: E402


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("end_250_check_document_journals_without_vat", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


class DocumentJournalsWithoutVatCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["dropdb", "--if-exists", TEST_DB], check=True)
        subprocess.run(["createdb", "-E", "UTF8", "-T", "template0", TEST_DB], check=True)
        cls.conn = psycopg2.connect(dbname=TEST_DB)
        cls.conn.autocommit = True

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        subprocess.run(["dropdb", "--if-exists", TEST_DB], check=True)

    def setUp(self):
        self.cr = self.conn.cursor()
        self.cr.execute(
            "DROP TABLE IF EXISTS account_journal, res_company, res_partner, ir_module_module, "
            "ir_config_parameter, %s, %s" % (OUTPUT, NOTES)
        )
        self.cr.execute(
            """
            CREATE TABLE ir_module_module (id serial PRIMARY KEY, name varchar UNIQUE NOT NULL, state varchar NOT NULL);
            CREATE TABLE ir_config_parameter (key varchar PRIMARY KEY, value text);
            CREATE TABLE res_partner (id serial PRIMARY KEY, name varchar, vat varchar);
            CREATE TABLE res_company (
                id serial PRIMARY KEY,
                name varchar NOT NULL,
                partner_id integer REFERENCES res_partner (id),
                parent_id integer REFERENCES res_company (id)
            );
            CREATE TABLE account_journal (
                id serial PRIMARY KEY,
                name jsonb NOT NULL,
                type varchar NOT NULL,
                active boolean NOT NULL DEFAULT true,
                company_id integer REFERENCES res_company (id),
                l10n_latam_use_documents boolean
            );
            CREATE TABLE {output} (
                id serial PRIMARY KEY,
                kind varchar NOT NULL,
                payload jsonb NOT NULL,
                create_date timestamp DEFAULT (now() at time zone 'UTC')
            )
            """.format(output=OUTPUT)
        )
        self.cr.execute(
            "INSERT INTO ir_module_module (name, state) VALUES ('l10n_latam_invoice_document', 'installed')"
        )
        self.cr.execute(
            "INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s)",
            (PARAMETER, json.dumps({"from_version": "18.0", "is_first_in_series": True, "is_last_in_series": True})),
        )

    def company(self, name, vat=None, parent_id=None):
        self.cr.execute("INSERT INTO res_partner (name, vat) VALUES (%s, %s) RETURNING id", (name, vat))
        partner_id = self.cr.fetchone()[0]
        self.cr.execute(
            "INSERT INTO res_company (name, partner_id, parent_id) VALUES (%s, %s, %s) RETURNING id",
            (name, partner_id, parent_id),
        )
        return self.cr.fetchone()[0]

    def journal(self, company_id, type="sale", use_documents=True, active=True, name=None):
        self.cr.execute(
            "INSERT INTO account_journal (name, type, active, company_id, l10n_latam_use_documents) "
            "VALUES (%s::jsonb, %s, %s, %s, %s) RETURNING id",
            (json.dumps({"en_US": name or "%s journal" % type}), type, active, company_id, use_documents),
        )
        return self.cr.fetchone()[0]

    def run_script(self, target=19, version="18.0.1.0.0"):
        with mock.patch.object(release, "version_info", (target, 0, 0, "final", 0, "")):
            script.migrate(self.cr, version)

    def notes(self):
        self.cr.execute("SELECT to_regclass(%s)", (NOTES,))
        if not self.cr.fetchone()[0]:
            return {}
        self.cr.execute("SELECT key, value FROM %s" % NOTES)
        return dict(self.cr.fetchall())

    def warnings(self):
        self.cr.execute("SELECT payload FROM %s WHERE kind = 'log' ORDER BY id" % OUTPUT)
        return [payload for (payload,) in self.cr.fetchall()]

    def test_auxiliary_branch_without_vat_is_warned(self):
        """The case of the ticket: the upgrade cleared the branch's Tax ID, its journals kept documents."""
        parent = self.company("Matriz", vat="30123456789")
        branch = self.company("Auxiliar", parent_id=parent)
        journal_id = self.journal(branch)
        self.run_script()
        [warning] = self.warnings()
        self.assertEqual(warning["type"], "warning")
        self.assertEqual(warning["module"], "l10n_latam_invoice_document")
        self.assertIn("'Auxiliar'", warning["message"])
        self.assertIn("(branch of %s)" % parent, warning["message"])
        self.assertIn(str(journal_id), warning["message"])

    def test_company_with_vat_is_not_warned(self):
        company = self.company("Matriz", vat="30123456789")
        self.journal(company)
        self.run_script()
        self.assertEqual(self.warnings(), [])

    def test_journal_without_documents_is_not_warned(self):
        company = self.company("Auxiliar")
        self.journal(company, use_documents=False)
        self.run_script()
        self.assertEqual(self.warnings(), [])

    def test_archived_journal_is_not_warned(self):
        company = self.company("Auxiliar")
        self.journal(company, active=False)
        self.run_script()
        self.assertEqual(self.warnings(), [])

    def test_bank_journal_is_not_warned(self):
        company = self.company("Auxiliar")
        self.journal(company, type="bank")
        self.run_script()
        self.assertEqual(self.warnings(), [])

    def test_every_journal_of_a_company_goes_in_one_warning(self):
        company = self.company("Auxiliar")
        sale_id = self.journal(company)
        purchase_id = self.journal(company, type="purchase")
        self.run_script()
        [warning] = self.warnings()
        self.assertIn("[%s, %s]" % (sale_id, purchase_id), warning["message"])
        self.assertIn("1 companies", warning["message"])

    def test_the_note_lists_every_journal_with_its_company_and_type(self):
        """What the customer note renders: one row per journal, and the type in its own words."""
        company = self.company("Auxiliar")
        self.journal(company, name="Ventas Preimpreso")
        self.journal(company, type="purchase", name="Compras Auxiliar")
        self.run_script()
        notes = self.notes()
        self.assertEqual(notes["diarios_documentos_sin_cuit_total"], 2)
        self.assertEqual(
            notes["diarios_documentos_sin_cuit"],
            [
                {"compania": "Auxiliar", "diario": "Ventas Preimpreso", "tipo": "Ventas"},
                {"compania": "Auxiliar", "diario": "Compras Auxiliar", "tipo": "Compras"},
            ],
        )

    def test_the_note_is_emitted_empty_when_nothing_matches(self):
        """Otherwise the note would render what an earlier jump left in the table."""
        company = self.company("Matriz", vat="30123456789")
        self.journal(company)
        self.run_script()
        notes = self.notes()
        self.assertEqual(notes["diarios_documentos_sin_cuit_total"], 0)
        self.assertEqual(notes["diarios_documentos_sin_cuit"], [])

    def test_a_skipped_run_writes_no_note(self):
        company = self.company("Auxiliar")
        self.journal(company)
        self.run_script(target=19, version="19.0.1.0.0")
        self.assertEqual(self.notes(), {})

    def test_minor_update_is_skipped(self):
        company = self.company("Auxiliar")
        self.journal(company)
        self.run_script(target=19, version="19.0.1.0.0")
        self.assertEqual(self.warnings(), [])

    def test_upgrade_to_20_still_checks(self):
        company = self.company("Auxiliar")
        self.journal(company)
        self.run_script(target=20, version="19.0.1.0.0")
        self.assertEqual(len(self.warnings()), 1)

    def test_database_without_latam_documents_is_skipped(self):
        self.cr.execute("UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'l10n_latam_invoice_document'")
        company = self.company("Auxiliar")
        self.journal(company)
        self.run_script()
        self.assertEqual(self.warnings(), [])


if __name__ == "__main__":
    unittest.main()
