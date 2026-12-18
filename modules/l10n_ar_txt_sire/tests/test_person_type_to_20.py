"""l10n_ar_txt_sire 18 -> 20: the SIRE person type survives the upgrade.

The tests create and drop their own Postgres database with the tables the script touches, so they
need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/l10n_ar_txt_sire/tests/test_person_type_to_20.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_l10n_ar_txt_sire_test")
SCRIPT = os.path.join(REPO, "modules", "l10n_ar_txt_sire", "20.0.1.0.0", "post-migration.py")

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
    spec = importlib.util.spec_from_file_location("l10n_ar_txt_sire_post_migration_20", SCRIPT)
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


class PersonTypeCase(unittest.TestCase):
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
        self.cr.execute("DROP TABLE IF EXISTS res_partner, %s, %s" % (script.PARTNER_BACKUP_TABLE, OUTPUT))
        # The backup table is there by default: what the pre-odoo leaves before the upgrade.
        self.cr.execute(
            """
            CREATE TABLE res_partner (id integer PRIMARY KEY, sire_person_type varchar);
            CREATE TABLE {backup} (id integer PRIMARY KEY, is_company boolean);
            CREATE TABLE {output} (id serial PRIMARY KEY, kind varchar NOT NULL, payload jsonb NOT NULL);
            """.format(backup=script.PARTNER_BACKUP_TABLE, output=OUTPUT)
        )

    def partner(self, partner_id, person_type=None):
        self.cr.execute("INSERT INTO res_partner VALUES (%s, %s)", (partner_id, person_type))

    def backed_up(self, rows):
        """What the old database said about each foreign partner: id -> is_company."""
        for partner_id, is_company in rows:
            self.cr.execute(
                "INSERT INTO %s VALUES (%%s, %%s)" % script.PARTNER_BACKUP_TABLE, (partner_id, is_company)
            )

    def migrate(self):
        script.migrate(self.cr, "18.0.1.1.0")

    def person_type_of(self, partner_id):
        self.cr.execute("SELECT sire_person_type FROM res_partner WHERE id = %s", (partner_id,))
        return self.cr.fetchone()[0]

    def warnings(self):
        self.cr.execute("SELECT payload->>'message' FROM %s WHERE kind = 'log' ORDER BY id" % OUTPUT)
        return [message for (message,) in self.cr.fetchall()]


class TestPersonType(PersonTypeCase):
    def test_a_company_is_a_legal_entity_and_an_individual_a_natural_person(self):
        """The two branches of is_company, which is what decides field 27 of the F2003."""
        self.partner(1)
        self.partner(2)
        self.backed_up([(1, True), (2, False)])
        self.migrate()
        self.assertEqual(self.person_type_of(1), "J")
        self.assertEqual(self.person_type_of(2), "F")
        self.assertEqual(self.warnings(), [])

    def test_a_partner_that_already_has_it_is_not_overwritten(self):
        """A value corrected by hand survives a second -u: without this the correction is lost."""
        self.partner(1, person_type="F")
        self.backed_up([(1, True)])
        self.migrate()
        self.assertEqual(self.person_type_of(1), "F")

    def test_a_partner_outside_the_backup_is_left_empty(self):
        """Not a foreign partner, so the F2003 never reports it: nothing to fill and nothing to warn."""
        self.partner(1)
        self.migrate()
        self.assertIsNone(self.person_type_of(1))
        self.assertEqual(self.warnings(), [])

    def test_without_the_backup_nobody_looked_and_it_is_warned(self):
        """No table is not "no foreign partners": the pre-odoo did not run and nobody can tell."""
        self.partner(1)
        self.cr.execute("DROP TABLE %s" % script.PARTNER_BACKUP_TABLE)
        self.migrate()
        self.assertIsNone(self.person_type_of(1))
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn(script.PARTNER_BACKUP_TABLE, self.warnings()[0])

    def test_a_second_run_changes_nothing(self):
        self.partner(1)
        self.backed_up([(1, True)])
        self.migrate()
        self.migrate()
        self.assertEqual(self.person_type_of(1), "J")
        self.assertEqual(self.warnings(), [])


if __name__ == "__main__":
    unittest.main()
