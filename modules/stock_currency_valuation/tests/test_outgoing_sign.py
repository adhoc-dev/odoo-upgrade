"""The sign of the value in currency of the outgoing moves, case by case.

The test creates and drops its own Postgres database with the table the script touches, so it
needs no Odoo running and no network, only an importable ``odoo.upgrade``.

    /home/odoo/venv/bin/python modules/stock_currency_valuation/tests/test_outgoing_sign.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point it at another checkout or another database.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_stock_currency_valuation_test")
SCRIPT = os.path.join(REPO, "modules", "stock_currency_valuation", "20.0.1.0.0", "post-migration.py")

try:
    import odoo.upgrade  # noqa: F401
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: F401

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402

from odoo.tools import SQL  # noqa: E402

from oba.output import TABLE as OUTPUT  # noqa: E402


class Cursor:
    """A psycopg2 cursor that takes ``odoo.tools.SQL``, the way Odoo's own cursor does."""

    def __init__(self, cr):
        self._cr = cr

    def execute(self, query, params=None):
        if isinstance(query, SQL):
            query, params, __ = query._sql_tuple
        return self._cr.execute(query, params)

    def __getattr__(self, name):
        return getattr(self._cr, name)


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("stock_currency_valuation_post_migration", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()

SCHEMA = """
    CREATE TABLE stock_move (
        id serial PRIMARY KEY,
        is_in boolean,
        is_out boolean,
        value numeric,
        value_in_currency numeric
    );
    CREATE TABLE {output} (id serial PRIMARY KEY, kind varchar NOT NULL, payload jsonb NOT NULL);
""".format(output=OUTPUT)


class OutgoingSignCase(unittest.TestCase):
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
        self.cr.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        self.cr.execute(SCHEMA)

    def move(self, value, value_in_currency, is_out=False, is_in=False):
        self.cr.execute(
            "INSERT INTO stock_move (is_in, is_out, value, value_in_currency) VALUES (%s, %s, %s, %s) RETURNING id",
            (is_in, is_out, value, value_in_currency),
        )
        return self.cr.fetchone()[0]

    def value_in_currency(self, move_id):
        self.cr.execute("SELECT value_in_currency FROM stock_move WHERE id = %s", (move_id,))
        return float(self.cr.fetchone()[0] or 0)

    def warnings(self):
        self.cr.execute("SELECT payload FROM {output} WHERE kind = 'log'".format(output=OUTPUT))
        return [row[0] if isinstance(row[0], dict) else json.loads(row[0]) for row in self.cr.fetchall()]

    def run_script(self):
        script.migrate(self.cr, "19.0.1.0.0")


class TestOutgoingSign(OutgoingSignCase):
    def test_outgoing_move_turns_negative(self):
        delivery = self.move(-600000, 400, is_out=True)
        self.run_script()
        self.assertEqual(self.value_in_currency(delivery), -400)
        self.assertEqual(self.warnings(), [])

    def test_incoming_and_internal_moves_are_left(self):
        receipt = self.move(1500000, 1000, is_in=True)
        internal = self.move(0, 250)
        self.run_script()
        self.assertEqual(self.value_in_currency(receipt), 1000)
        self.assertEqual(self.value_in_currency(internal), 250)

    def test_moves_without_value_in_currency_are_left(self):
        plain = self.move(-600000, 0, is_out=True)
        empty = self.move(-600000, None, is_out=True)
        self.run_script()
        self.assertEqual(self.value_in_currency(plain), 0)
        self.cr.execute("SELECT value_in_currency FROM stock_move WHERE id = %s", (empty,))
        self.assertIsNone(self.cr.fetchone()[0])
        self.assertEqual(self.warnings(), [])

    def test_a_second_run_changes_nothing(self):
        delivery = self.move(-600000, 400, is_out=True)
        self.run_script()
        self.run_script()
        self.assertEqual(self.value_in_currency(delivery), -400)


class TestPositiveCompanyValue(OutgoingSignCase):
    def test_outgoing_move_still_positive_in_company_currency_is_reported(self):
        delivery = self.move(600000, 400, is_out=True)
        plain = self.move(600000, 0, is_out=True)
        self.run_script()
        # It goes by is_out, as the engine of 20, whatever the upgrade left in company currency.
        self.assertEqual(self.value_in_currency(delivery), -400)
        warnings = self.warnings()
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["type"], "warning")
        self.assertEqual(warnings[0]["module"], "stock_currency_valuation")
        self.assertIn(str(delivery), warnings[0]["message"])
        # A product valued in no currency is no business of this module.
        self.assertNotIn("%s]" % plain, warnings[0]["message"])


class TestWithoutTheColumn(OutgoingSignCase):
    def test_without_the_column_it_does_nothing(self):
        self.cr.execute("ALTER TABLE stock_move DROP COLUMN value_in_currency")
        self.run_script()
        self.assertEqual(self.warnings(), [])


if __name__ == "__main__":
    unittest.main()
