"""The regime of the 19 withholding lines of 16/17 goes to their account.payment.withholding.line.

The tests create and drop their own Postgres database with the tables the script touches, so they need no
Odoo running, only importable.

    /home/odoo/venv/bin/python modules/l10n_ar_tax_backward_compatibility/tests/test_regime_to_20.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_l10n_ar_tax_backward_compatibility_test")
SCRIPT = os.path.join(REPO, "modules", "l10n_ar_tax_backward_compatibility", "20.0.1.0.0", "post-migration.py")

try:
    import odoo.upgrade  # noqa: E402
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: E402, F401

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402

from oba.output import TABLE as OUTPUT  # noqa: E402


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("l10n_ar_tax_backward_compatibility_post_migration_20", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()

class Cursor:
    """A psycopg2 cursor that also takes the ``odoo.tools.SQL`` objects of the script, as Odoo's does."""

    def __init__(self, cr):
        self._cr = cr

    def execute(self, query, params=None):
        if hasattr(query, "_sql_tuple"):
            query, params = query._sql_tuple[:2]
        return self._cr.execute(query, params)

    def __getattr__(self, name):
        return getattr(self._cr, name)


class RegimeCase(unittest.TestCase):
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
        self.cr = Cursor(self.conn.cursor())
        self.cr.execute(
            "DROP TABLE IF EXISTS %s, %s, %s, %s"
            % (script.OLD_TABLE, script.NEW_TABLE, script.MAP_TABLE, OUTPUT)
        )
        self.cr.execute(
            """
            CREATE TABLE l10n_ar_payment_withholding (
                id integer PRIMARY KEY, payment_id integer, regime_code varchar
            );
            CREATE TABLE account_payment_withholding_line (
                id integer PRIMARY KEY, payment_id integer, regime_code varchar
            );
            CREATE TABLE l10n_ar_payment_withholding_map_bu (
                old_id integer PRIMARY KEY, new_id integer NOT NULL, payment_id integer NOT NULL,
                gross_done boolean NOT NULL DEFAULT FALSE
            );
            CREATE TABLE {output} (id serial PRIMARY KEY, kind varchar NOT NULL, payload jsonb NOT NULL);
            """.format(output=OUTPUT)
        )

    def line(self, old_id, new_id, code=None, mapped=True):
        """An old line with its regime and the new line l10n_ar_tax made of it."""
        self.cr.execute(
            "INSERT INTO l10n_ar_payment_withholding VALUES (%s, %s, %s)", (old_id, old_id, code)
        )
        if mapped:
            self.cr.execute(
                "INSERT INTO account_payment_withholding_line (id, payment_id) VALUES (%s, %s)", (new_id, old_id)
            )
            self.cr.execute(
                "INSERT INTO l10n_ar_payment_withholding_map_bu VALUES (%s, %s, %s)", (old_id, new_id, old_id)
            )

    def new_lines(self):
        self.cr.execute("SELECT id, regime_code FROM account_payment_withholding_line ORDER BY id")
        return self.cr.fetchall()

    def logs(self):
        self.cr.execute("SELECT payload FROM %s WHERE kind = 'log' ORDER BY id" % OUTPUT)
        return [payload for (payload,) in self.cr.fetchall()]

    def test_lines_with_regime_keep_it(self):
        self.line(1, 101, code="078")
        self.line(2, 102)
        # a line of the core 20, not made from a 19 line, is not touched
        self.cr.execute("INSERT INTO account_payment_withholding_line (id, payment_id) VALUES (200, 99)")

        script.migrate(self.cr, "19.0.1.0.0")

        self.assertEqual(self.new_lines(), [(101, "078"), (102, None), (200, None)])
        self.assertEqual(self.logs(), [])

    def test_second_run_changes_nothing(self):
        self.line(1, 101, code="078")
        script.migrate(self.cr, "19.0.1.0.0")
        self.cr.execute("UPDATE account_payment_withholding_line SET regime_code = 'NEW'")

        script.migrate(self.cr, "19.0.1.0.0")

        self.assertEqual(self.new_lines(), [(101, "NEW")])

    def test_line_with_regime_not_moved_by_l10n_ar_tax_is_warned(self):
        self.line(1, 101, code="078", mapped=False)
        self.line(2, 102, mapped=False)

        script.migrate(self.cr, "19.0.1.0.0")

        self.assertEqual(self.new_lines(), [])
        [log] = self.logs()
        self.assertEqual(log["type"], "warning")
        self.assertEqual(log["module"], "l10n_ar_tax_backward_compatibility")
        self.assertIn("ids [1]", log["message"])

    def test_without_the_map_table_it_stops_with_an_error(self):
        self.line(1, 101, code="078")
        self.cr.execute("DROP TABLE l10n_ar_payment_withholding_map_bu")

        script.migrate(self.cr, "19.0.1.0.0")

        self.assertEqual(self.new_lines(), [(101, None)])
        [log] = self.logs()
        self.assertEqual(log["type"], "error")

    def test_without_the_old_table_it_does_nothing(self):
        self.cr.execute("DROP TABLE l10n_ar_payment_withholding")

        script.migrate(self.cr, "19.0.1.0.0")

        self.assertEqual(self.logs(), [])


if __name__ == "__main__":
    unittest.main()
