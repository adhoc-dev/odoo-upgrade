"""modules/account_ux/20.0.1.0.0/post-migration.py on the payments, case by case.

The test creates and drops its own Postgres database with the table the script touches, so it
needs no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/account_ux/tests/test_payment_state_to_20.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point it at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_account_ux_payment_state_test")
SCRIPT = os.path.join(REPO, "modules", "account_ux", "20.0.1.0.0", "post-migration.py")

try:
    import odoo.upgrade  # noqa: F401
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: F401, E402

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402
from odoo.tools import SQL  # noqa: E402


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("account_ux_200_post_migration", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


class Cursor:
    """A psycopg2 cursor that also takes the ``SQL`` objects of Odoo, as the migration cursor."""

    def __init__(self, cr):
        self._cr = cr

    def execute(self, query, params=None):
        if isinstance(query, SQL):
            query, params, _fields = query._sql_tuple
        return self._cr.execute(query, params)

    def __getattr__(self, name):
        return getattr(self._cr, name)


class PaymentStateCase(unittest.TestCase):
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
        self.cr.execute("DROP TABLE IF EXISTS account_payment")
        self.cr.execute(
            "CREATE TABLE account_payment (id integer PRIMARY KEY, state varchar, move_id integer, is_matched boolean)"
        )

    def payment(self, pid, state, move_id=1, is_matched=False):
        self.cr.execute("INSERT INTO account_payment VALUES (%s, %s, %s, %s)", (pid, state, move_id, is_matched))

    def state(self, pid):
        self.cr.execute("SELECT state FROM account_payment WHERE id = %s", (pid,))
        return self.cr.fetchone()[0]

    def reset(self):
        script.reset_payments_not_matched_with_the_bank(self.cr)


class TestPaymentState(PaymentStateCase):
    def test_a_reconciled_payment_without_bank_match_goes_back_to_paid(self):
        self.payment(1, "reconciled", is_matched=False)

        self.reset()

        self.assertEqual(self.state(1), "paid")

    def test_a_reconciled_payment_with_a_null_match_goes_back_to_paid(self):
        self.payment(1, "reconciled", is_matched=None)

        self.reset()

        self.assertEqual(self.state(1), "paid")

    def test_a_payment_matched_with_the_bank_stays_reconciled(self):
        self.payment(1, "reconciled", is_matched=True)

        self.reset()

        self.assertEqual(self.state(1), "reconciled")

    def test_a_reconciled_payment_without_journal_entry_is_left_alone(self):
        self.payment(1, "reconciled", move_id=None, is_matched=False)

        self.reset()

        self.assertEqual(self.state(1), "reconciled")

    def test_the_other_states_are_left_alone(self):
        for pid, state in enumerate(["draft", "paid", "canceled", "rejected"], start=1):
            self.payment(pid, state, is_matched=False)

        self.reset()

        for pid, state in enumerate(["draft", "paid", "canceled", "rejected"], start=1):
            self.assertEqual(self.state(pid), state)

    def test_a_second_run_changes_nothing(self):
        self.payment(1, "reconciled", is_matched=False)
        self.reset()

        self.reset()

        self.assertEqual(self.cr.rowcount, 0)
        self.assertEqual(self.state(1), "paid")


if __name__ == "__main__":
    unittest.main(verbosity=2)
