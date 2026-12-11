"""Export access of base_export_manager across the pass to 20, from ir.model.access to ir.access.

Covers scripts/pre_odoo/190_200/020-backup_export_access.py and
modules/base_export_manager/20.0.1.0.0/end-migration.py. The tests create and drop their own
Postgres database with the tables the scripts touch, and swap ir_model_access and ir_rule for
ir_access to stand for the pass, so they need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/base_export_manager/tests/test_export_access.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_export_access_test")
BACKUP = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "020-backup_export_access.py")
RESTORE = os.path.join(REPO, "modules", "base_export_manager", "20.0.1.0.0", "end-migration.py")

try:
    import odoo.upgrade  # noqa: F401
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: F401, E402

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402
from odoo.tools import SQL  # noqa: E402


def _load_script(name, path):
    """Load a script by path: the folders are not packages and the names have dashes."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup = _load_script("pre_odoo_020_backup_export_access", BACKUP)
restore = _load_script("base_export_manager_200_end_migration", RESTORE)

SALES, STOCK = 1, 2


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


class TestExportAccess(unittest.TestCase):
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
        self.cr.execute(
            """
            CREATE TABLE ir_module_module (id serial PRIMARY KEY, name varchar UNIQUE NOT NULL, state varchar NOT NULL);
            CREATE TABLE ir_config_parameter (key varchar PRIMARY KEY, value text);
            CREATE TABLE ir_model (id serial PRIMARY KEY, model varchar UNIQUE NOT NULL);
            CREATE TABLE ir_model_access (
                id serial PRIMARY KEY, model_id integer NOT NULL, group_id integer,
                active boolean NOT NULL DEFAULT TRUE, perm_export boolean DEFAULT TRUE
            );
            CREATE TABLE ir_rule (id serial PRIMARY KEY, model_id integer NOT NULL, active boolean NOT NULL DEFAULT TRUE);
            CREATE TABLE rule_group_rel (rule_group_id integer NOT NULL, group_id integer NOT NULL);
            INSERT INTO ir_module_module (name, state) VALUES ('base_export_manager', 'installed');
            INSERT INTO ir_model (model) VALUES ('sale.order'), ('stock.picking'), ('res.partner');
            """
        )

    def acl(self, model, group, perm_export, active=True):
        self.cr.execute(
            """
            INSERT INTO ir_model_access (model_id, group_id, active, perm_export)
            SELECT id, %s, %s, %s FROM ir_model WHERE model = %s
            """,
            (group, active, perm_export, model),
        )

    def rule(self, model, groups, active=True):
        self.cr.execute(
            "INSERT INTO ir_rule (model_id, active) SELECT id, %s FROM ir_model WHERE model = %s RETURNING id",
            (active, model),
        )
        rule_id = self.cr.fetchone()[0]
        for group in groups:
            self.cr.execute("INSERT INTO rule_group_rel VALUES (%s, %s)", (rule_id, group))

    def upgrade(self):
        """What the pass does: each ACL and rule becomes ir.access records, and perm_export is born True."""
        self.cr.execute(
            """
            CREATE TABLE ir_access (
                id serial PRIMARY KEY, model_id integer NOT NULL, group_id integer,
                operation varchar NOT NULL, perm_export boolean DEFAULT TRUE
            );
            INSERT INTO ir_access (model_id, group_id, operation)
            SELECT model_id, group_id, op FROM ir_model_access, unnest(ARRAY['r', 'wcd']) op;
            INSERT INTO ir_access (model_id, group_id, operation)
            SELECT r.model_id, g.group_id, 'crud' FROM ir_rule r JOIN rule_group_rel g ON g.rule_group_id = r.id;
            DROP TABLE ir_model_access, ir_rule, rule_group_rel;
            """
        )

    def can_export(self):
        """The pairs base_export_manager 20 lets export: any ir.access of the group allows it."""
        self.cr.execute(
            """
            SELECT m.model, a.group_id FROM ir_access a JOIN ir_model m ON m.id = a.model_id
             WHERE a.group_id IS NOT NULL
             GROUP BY m.model, a.group_id HAVING bool_or(a.perm_export) ORDER BY 1, 2
            """
        )
        return self.cr.fetchall()

    def test_a_group_without_export_keeps_it_off(self):
        self.acl("sale.order", SALES, True)
        self.acl("stock.picking", SALES, False)
        self.acl("stock.picking", STOCK, True)
        backup.migrate(self.cr, None)
        self.upgrade()
        restore.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.can_export(), [("sale.order", SALES), ("stock.picking", STOCK)])

    def test_without_the_scripts_export_comes_back(self):
        """The bug the scripts fix: without them, the pass gives export access back."""
        self.acl("stock.picking", SALES, False)
        self.upgrade()
        self.assertEqual(self.can_export(), [("stock.picking", SALES)])

    def test_one_acl_with_export_is_enough(self):
        """In 19 another ACL of the same group on the model allowed it: it still does."""
        self.acl("stock.picking", SALES, False)
        self.acl("stock.picking", SALES, True)
        backup.migrate(self.cr, None)
        self.upgrade()
        restore.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.can_export(), [("stock.picking", SALES)])

    def test_archived_and_global_acls_are_not_backed_up(self):
        self.acl("stock.picking", SALES, False, active=False)
        self.acl("res.partner", None, False)
        backup.migrate(self.cr, None)
        self.cr.execute("SELECT count(*) FROM %s" % backup.BACKUP_TABLE)
        self.assertEqual(self.cr.fetchone()[0], 0)

    def test_a_group_with_only_a_rule_does_not_export(self):
        """In 19 a rule never gave export access; in 20 it is an ir.access that would."""
        self.acl("sale.order", SALES, False)
        self.rule("sale.order", [STOCK])
        backup.migrate(self.cr, None)
        self.upgrade()
        restore.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.can_export(), [])

    def test_a_rule_does_not_take_export_from_an_acl(self):
        """The group also has an ACL that allowed it in 19: it still exports."""
        self.acl("sale.order", SALES, True)
        self.rule("sale.order", [SALES])
        self.rule("stock.picking", [STOCK], active=False)
        backup.migrate(self.cr, None)
        self.upgrade()
        restore.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.can_export(), [("sale.order", SALES), ("stock.picking", STOCK)])

    def test_no_backup_without_the_module(self):
        self.cr.execute("UPDATE ir_module_module SET state = 'uninstalled'")
        self.acl("stock.picking", SALES, False)
        backup.migrate(self.cr, None)
        self.cr.execute("SELECT to_regclass(%s)", (backup.BACKUP_TABLE,))
        self.assertIsNone(self.cr.fetchone()[0])

    def test_no_backup_leaves_ir_access_as_it_is(self):
        self.acl("stock.picking", SALES, False)
        self.upgrade()
        restore.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.can_export(), [("stock.picking", SALES)])

    def test_a_second_run_changes_nothing(self):
        self.acl("stock.picking", SALES, False)
        self.acl("sale.order", SALES, True)
        backup.migrate(self.cr, None)
        self.upgrade()
        restore.migrate(self.cr, "19.0.1.0.0")
        first = self.can_export()
        restore.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(self.can_export(), first)


if __name__ == "__main__":
    unittest.main()
