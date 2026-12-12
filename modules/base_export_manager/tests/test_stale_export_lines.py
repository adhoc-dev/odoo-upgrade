"""modules/base_export_manager/20.0.1.0.0/pre-migration.py, case by case.

The tests create and drop their own Postgres database with the tables the script touches, so they
need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/base_export_manager/tests/test_stale_export_lines.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_stale_export_lines_test")
SCRIPT = os.path.join(REPO, "modules", "base_export_manager", "20.0.1.0.0", "pre-migration.py")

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
    spec = importlib.util.spec_from_file_location("base_export_manager_200_pre_migration", SCRIPT)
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


class StaleExportLinesCase(unittest.TestCase):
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
        self.cr.execute("DROP TABLE IF EXISTS ir_model_data, ir_exports_line, ir_exports, ir_model_fields")
        self.cr.execute(
            """
            CREATE TABLE ir_model_fields (
                id serial PRIMARY KEY, model varchar NOT NULL, name varchar NOT NULL, relation varchar
            );
            CREATE TABLE ir_exports (id serial PRIMARY KEY, resource varchar);
            CREATE TABLE ir_exports_line (id serial PRIMARY KEY, name varchar, export_id integer);
            CREATE TABLE ir_model_data (
                id serial PRIMARY KEY, module varchar NOT NULL, name varchar NOT NULL,
                model varchar NOT NULL, res_id integer, noupdate boolean DEFAULT FALSE
            );
            INSERT INTO ir_model_fields (model, name, relation) VALUES
                ('account.asset', 'name', NULL),
                ('account.asset', 'company_id', 'res.company'),
                ('res.company', 'name', NULL);
            INSERT INTO ir_exports (id, resource) VALUES (1, 'account.asset');
            """
        )

    def line(self, name, xmlid="account_asset.line", noupdate=False):
        """A line of the account.asset template, with its xmlid unless ``xmlid`` is None."""
        self.cr.execute("INSERT INTO ir_exports_line (name, export_id) VALUES (%s, 1) RETURNING id", (name,))
        line_id = self.cr.fetchone()[0]
        if xmlid:
            module, xml_name = xmlid.split(".")
            self.cr.execute(
                """
                INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
                VALUES (%s, %s, 'ir.exports.line', %s, %s)
                """,
                (module, xml_name, line_id, noupdate),
            )
        return line_id

    def frozen(self):
        self.cr.execute("SELECT module || '.' || name FROM ir_model_data WHERE noupdate ORDER BY name")
        return [xmlid for (xmlid,) in self.cr.fetchall()]

    def test_line_of_a_removed_field_is_frozen(self):
        """The case of the nightly: account_asset still lists method_number, which 20 removed."""
        self.line("method_number", "account_asset.line_method_number")
        self.line("name", "account_asset.line_name")
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.frozen(), ["account_asset.line_method_number"])

    def test_subfield_path_is_followed(self):
        """A path is checked field by field, through the relation of each one."""
        self.line("company_id/name", "account_asset.line_company_name")
        self.line("company_id/gone", "account_asset.line_company_gone")
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.frozen(), ["account_asset.line_company_gone"])

    def test_path_with_a_dot_is_left_alone(self):
        """base_export_manager does not check a name with a dot (".id"), so neither does the script."""
        self.line(".id", "account_asset.line_db_id")
        self.line("company_id/.id", "account_asset.line_company_db_id")
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.frozen(), [])

    def test_line_without_xmlid_is_left_alone(self):
        """A line that a user made is not rewritten by the -u: nothing to protect."""
        self.line("method_number", xmlid=None)
        script.migrate(self.cr, "19.0.1.0.0")
        self.cr.execute("SELECT count(*) FROM ir_model_data")
        self.assertEqual(self.cr.fetchone()[0], 0)

    def test_second_run_changes_nothing(self):
        self.line("method_number", "account_asset.line_method_number")
        self.line("other_gone", "account_asset.line_other_gone", noupdate=True)
        script.migrate(self.cr, "19.0.1.0.0")
        script.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.frozen(), ["account_asset.line_method_number", "account_asset.line_other_gone"])


if __name__ == "__main__":
    unittest.main()
