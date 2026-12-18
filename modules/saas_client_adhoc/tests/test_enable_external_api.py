"""20.0.0.0/post-migration.py of saas_client_adhoc, case by case.

The tests create and drop their own Postgres database with the table the script touches,
so they need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/saas_client_adhoc/tests/test_enable_external_api.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_enable_external_api_test")
SCRIPT = os.path.join(REPO, "modules", "saas_client_adhoc", "20.0.0.0", "post-migration.py")

try:
    import odoo.upgrade  # noqa: E402
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: E402

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402
from odoo.tools import SQL  # noqa: E402
from oba.request_context import PARAMETER as CONTEXT  # noqa: E402


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("saas_client_adhoc_post_migration", SCRIPT)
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


class EnableExternalApiCase(unittest.TestCase):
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
        self.cr.execute("DROP TABLE IF EXISTS ir_config_parameter")
        self.cr.execute(
            """
            CREATE TABLE ir_config_parameter (
                id serial PRIMARY KEY,
                key varchar NOT NULL UNIQUE,
                value text NOT NULL,
                create_uid integer,
                create_date timestamp,
                write_uid integer,
                write_date timestamp
            )
            """
        )

    def request(self, parameters):
        self.cr.execute(
            "INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s)",
            (CONTEXT, json.dumps({"parameters": parameters})),
        )

    def agreement(self):
        self.cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s", (script.AGREEMENT,))
        row = self.cr.fetchone()
        return row and row[0]

    def test_customer_said_yes_enables_the_api(self):
        self.request({script.TICKET_PARAMETER: True})
        script.migrate(self.cr, "19.0.1.0.0")
        login, user_id, date = self.agreement().split("|")
        self.assertEqual((login, user_id), (script.AGREEMENT_LOGIN, "1"))
        self.assertRegex(date, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

    def test_customer_said_no_keeps_the_api_blocked(self):
        self.request({script.TICKET_PARAMETER: False})
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertIsNone(self.agreement())

    def test_without_request_keeps_the_api_blocked(self):
        """Runbot and a local -u have no request context."""
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertIsNone(self.agreement())

    def test_keeps_an_agreement_of_an_administrator(self):
        self.request({script.TICKET_PARAMETER: True})
        self.cr.execute(
            "INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s)",
            (script.AGREEMENT, "admin|2|2026-01-01 00:00:00"),
        )
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.agreement(), "admin|2|2026-01-01 00:00:00")

    def test_second_run_changes_nothing(self):
        self.request({script.TICKET_PARAMETER: True})
        script.migrate(self.cr, "19.0.1.0.0")
        first = self.agreement()
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.agreement(), first)


if __name__ == "__main__":
    unittest.main()
