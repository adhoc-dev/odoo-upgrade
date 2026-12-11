"""What the saas_client_l10n_cl end-migration does with the SII send cron of bmya.

The test creates and drops its own Postgres database with the tables the script touches, so
it needs no Odoo running and no network, only an importable ``odoo.upgrade``.

    /home/odoo/venv/bin/python modules/saas_client_l10n_cl/tests/test_restore_send_cron.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point it at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_saas_client_l10n_cl_test")
SCRIPT = os.path.join(REPO, "modules", "saas_client_l10n_cl", "20.0.1.0.0", "end-migration.py")

try:
    import odoo.upgrade  # noqa: F401
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: F401

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402

from odoo.tools import SQL  # noqa: E402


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
    spec = importlib.util.spec_from_file_location("saas_client_l10n_cl_end_migration", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()
BACKUP = script.BACKUP_TABLE
SEND_CRON = 7

SCHEMA = """
    CREATE TABLE ir_model_data (
        id serial PRIMARY KEY, module varchar, name varchar, model varchar, res_id integer,
        noupdate boolean
    );
    CREATE TABLE ir_cron (
        id serial PRIMARY KEY, active boolean, interval_number integer,
        interval_type varchar, nextcall timestamp
    );
    INSERT INTO ir_cron (id, active, interval_number, interval_type, nextcall)
         VALUES (%(cron)s, true, 1, 'hours', '2026-12-11 15:00:00');
    INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
         VALUES ('l10n_cl_edi_fix_send_dte', 'ir_cron_send_dte_to_sii', 'ir.cron', %(cron)s, true);
"""

BACKUP_SCHEMA = """
    CREATE TABLE {backup} (
        id integer PRIMARY KEY, active boolean, interval_number integer,
        interval_type varchar, nextcall timestamp
    );
""".format(backup=BACKUP)


class TestRestoreSendCron(unittest.TestCase):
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
        self.cr.execute(SCHEMA, {"cron": SEND_CRON})

    def backed_up(self, active, interval_number, interval_type):
        self.cr.execute(BACKUP_SCHEMA)
        self.cr.execute(
            "INSERT INTO {backup} VALUES (1, %s, %s, %s, '2026-11-02 22:00:00')".format(backup=BACKUP),
            (active, interval_number, interval_type),
        )

    def cron(self):
        self.cr.execute("SELECT active, interval_number, interval_type FROM ir_cron WHERE id = %s", (SEND_CRON,))
        return self.cr.fetchone()

    def test_the_cron_of_19_is_copied(self):
        self.backed_up(True, 1, "days")
        script._restore_send_cron(self.cr)
        self.assertEqual(self.cron(), (True, 1, "days"))

    def test_an_inactive_cron_of_19_stays_inactive(self):
        self.backed_up(False, 1, "days")
        script._restore_send_cron(self.cr)
        self.assertEqual(self.cron(), (False, 1, "days"))

    def test_a_deleted_cron_of_19_leaves_it_inactive(self):
        """The database did not send to the SII on its own in 19, and it does not start in 20."""
        self.cr.execute(BACKUP_SCHEMA)
        script._restore_send_cron(self.cr)
        self.assertEqual(self.cron(), (False, 1, "hours"))

    def test_without_the_backup_table_it_is_not_touched(self):
        """Nobody looked at the cron of 19: the default of bmya stays."""
        script._restore_send_cron(self.cr)
        self.assertEqual(self.cron(), (True, 1, "hours"))

    def test_a_second_run_changes_nothing(self):
        self.cr.execute(BACKUP_SCHEMA)
        script._restore_send_cron(self.cr)
        script._restore_send_cron(self.cr)
        self.assertEqual(self.cron(), (False, 1, "hours"))


if __name__ == "__main__":
    unittest.main()
