"""The l10n_ar_edi_ux post-migration that moves afip.activity to l10n_ar.arca.activity.

The test creates and drops its own Postgres database with the tables the script reads, so
it needs no Odoo running and no network, only an importable ``odoo.upgrade``.
``util.remove_model`` needs the whole Odoo metadata, so it is replaced by a stub that
records the call.

    /home/odoo/venv/bin/python modules/l10n_ar_edi_ux/tests/test_afip_activity_to_arca.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point it at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest
from unittest import mock

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_l10n_ar_edi_ux_arca_activity_test")
SCRIPT = os.path.join(REPO, "modules", "l10n_ar_edi_ux", "19.0.1.10.0", "post-migration.py")

try:
    import odoo.upgrade  # noqa: F401
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: F401

import psycopg2  # noqa: E402


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("l10n_ar_edi_ux_post_migration", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()

SCHEMA = """
    CREATE TABLE ir_module_module (id serial PRIMARY KEY, name varchar UNIQUE NOT NULL, state varchar NOT NULL);
    CREATE TABLE res_partner (id serial PRIMARY KEY, name varchar);
    CREATE TABLE afip_activity (id serial PRIMARY KEY, code varchar NOT NULL UNIQUE, name varchar NOT NULL);
    CREATE TABLE res_partner_afip_activity_rel (
        partner_id integer NOT NULL REFERENCES res_partner (id) ON DELETE CASCADE,
        afip_activity_id integer NOT NULL REFERENCES afip_activity (id) ON DELETE CASCADE,
        PRIMARY KEY (partner_id, afip_activity_id)
    );
    CREATE TABLE l10n_ar_arca_activity (
        id serial PRIMARY KEY,
        code varchar NOT NULL UNIQUE,
        name varchar NOT NULL,
        create_uid integer,
        create_date timestamp,
        write_uid integer,
        write_date timestamp
    );
    CREATE TABLE res_partner_arca_activity_rel (
        partner_id integer NOT NULL REFERENCES res_partner (id) ON DELETE CASCADE,
        arca_activity_id integer NOT NULL REFERENCES l10n_ar_arca_activity (id) ON DELETE CASCADE,
        PRIMARY KEY (partner_id, arca_activity_id)
    );
"""

TABLES = (
    "res_partner_arca_activity_rel, l10n_ar_arca_activity, res_partner_afip_activity_rel, "
    "afip_activity, res_partner, ir_module_module"
)


class ArcaActivityCase(unittest.TestCase):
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
        self.cr.execute(f"DROP TABLE IF EXISTS {TABLES}")
        self.cr.execute(SCHEMA)
        self.installed("l10n_ar_edi_ux")
        self.remove_model = mock.patch.object(script.util, "remove_model").start()
        self.addCleanup(mock.patch.stopall)

    def installed(self, module, state="installed"):
        self.cr.execute("INSERT INTO ir_module_module (name, state) VALUES (%s, %s)", (module, state))

    def partner(self, name):
        self.cr.execute("INSERT INTO res_partner (name) VALUES (%s) RETURNING id", (name,))
        return self.cr.fetchone()[0]

    def old_activity(self, code, name, partners=()):
        self.cr.execute("INSERT INTO afip_activity (code, name) VALUES (%s, %s) RETURNING id", (code, name))
        activity_id = self.cr.fetchone()[0]
        for partner_id in partners:
            self.cr.execute(
                "INSERT INTO res_partner_afip_activity_rel (partner_id, afip_activity_id) VALUES (%s, %s)",
                (partner_id, activity_id),
            )
        return activity_id

    def arca_activity(self, code, name):
        self.cr.execute("INSERT INTO l10n_ar_arca_activity (code, name) VALUES (%s, %s) RETURNING id", (code, name))
        return self.cr.fetchone()[0]

    def run_script(self):
        script.migrate(self.cr, "19.0.1.9.0")

    def partner_codes(self, partner_id):
        self.cr.execute(
            """
            SELECT act.code
              FROM res_partner_arca_activity_rel rel
              JOIN l10n_ar_arca_activity act ON act.id = rel.arca_activity_id
             WHERE rel.partner_id = %s
             ORDER BY act.code
            """,
            (partner_id,),
        )
        return [code for (code,) in self.cr.fetchall()]

    def arca_codes(self):
        self.cr.execute("SELECT code FROM l10n_ar_arca_activity ORDER BY code")
        return [code for (code,) in self.cr.fetchall()]

    def table_exists(self, table):
        self.cr.execute("SELECT to_regclass(%s)", (table,))
        return self.cr.fetchone()[0] is not None


class TestPartnerActivities(ArcaActivityCase):
    def test_link_moves_to_the_arca_activity_with_the_same_code(self):
        """The ARCA catalog already has the code: the partner points to it, nothing is created."""
        partner = self.partner("Proveedor")
        self.arca_activity("620100", "Servicios de consultores en informática")
        self.old_activity("620100", "Servicios de consultores en informática (viejo)", [partner])

        self.run_script()

        self.assertEqual(self.partner_codes(partner), ["620100"])
        self.assertEqual(self.arca_codes(), ["620100"])

    def test_code_missing_in_arca_is_created_with_the_old_name(self):
        """The padron update creates the codes it does not know; the migration does the same."""
        partner = self.partner("Proveedor")
        self.old_activity("883000", "Actividad vieja", [partner])

        self.run_script()

        self.assertEqual(self.partner_codes(partner), ["883000"])
        self.cr.execute("SELECT name FROM l10n_ar_arca_activity WHERE code = '883000'")
        self.assertEqual(self.cr.fetchone()[0], "Actividad vieja")

    def test_old_activity_without_partners_is_not_created(self):
        """Only what some partner uses is worth bringing; the rest of the old catalog is noise."""
        self.old_activity("111111", "Sin uso")

        self.run_script()

        self.assertEqual(self.arca_codes(), [])

    def test_link_already_in_the_new_table_is_kept_once(self):
        """A padron update after the jump may have linked it already."""
        partner = self.partner("Proveedor")
        arca_id = self.arca_activity("620100", "Consultoría")
        self.cr.execute(
            "INSERT INTO res_partner_arca_activity_rel (partner_id, arca_activity_id) VALUES (%s, %s)",
            (partner, arca_id),
        )
        self.old_activity("620100", "Consultoría", [partner])

        self.run_script()

        self.assertEqual(self.partner_codes(partner), ["620100"])


class TestOldModel(ArcaActivityCase):
    def test_without_mendoza_the_old_model_is_removed(self):
        partner = self.partner("Proveedor")
        self.old_activity("620100", "Consultoría", [partner])

        self.run_script()

        self.remove_model.assert_called_once_with(self.cr, "afip.activity")
        self.assertFalse(self.table_exists("res_partner_afip_activity_rel"))
        self.assertEqual(self.partner_codes(partner), ["620100"])

    def test_with_mendoza_the_old_model_and_its_links_stay(self):
        """Mendoza reads the aliquots of afip_activity; if its migration is ever asked for, the data must be there."""
        self.installed("l10n_ar_account_tax_settlement_mendoza")
        partner = self.partner("Proveedor")
        self.old_activity("620100", "Consultoría", [partner])

        self.run_script()

        self.remove_model.assert_not_called()
        self.assertTrue(self.table_exists("res_partner_afip_activity_rel"))
        self.assertEqual(self.partner_codes(partner), ["620100"])

    def test_without_the_old_table_nothing_happens(self):
        """A database born in 19, or one where a previous run already cleaned up."""
        self.cr.execute("DROP TABLE res_partner_afip_activity_rel, afip_activity")

        self.run_script()

        self.remove_model.assert_not_called()

    def test_running_twice_with_mendoza_does_not_duplicate(self):
        self.installed("l10n_ar_account_tax_settlement_mendoza")
        partner = self.partner("Proveedor")
        self.old_activity("883000", "Actividad vieja", [partner])

        self.run_script()
        self.run_script()

        self.assertEqual(self.partner_codes(partner), ["883000"])
        self.assertEqual(self.arca_codes(), ["883000"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
