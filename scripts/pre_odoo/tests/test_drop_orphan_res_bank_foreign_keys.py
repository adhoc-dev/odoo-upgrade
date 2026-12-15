"""The foreign keys that ``scripts/pre_odoo/190_200/090-drop_orphan_res_bank_foreign_keys.py`` drops.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_drop_orphan_res_bank_foreign_keys.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "090-drop_orphan_res_bank_foreign_keys.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s090_drop_orphan_res_bank_foreign_keys", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


drop_foreign_keys = _load_script()


class TestDropOrphanResBankForeignKeys(OldDatabaseCase):
    TABLES = """
        CREATE TABLE res_bank (id serial PRIMARY KEY);
        CREATE TABLE res_partner (id serial PRIMARY KEY);
        CREATE TABLE res_partner_bank (id serial PRIMARY KEY, bank_id integer REFERENCES res_bank);
        CREATE TABLE account_check_bu (
            id serial PRIMARY KEY,
            bank_id integer REFERENCES res_bank,
            partner_id integer REFERENCES res_partner
        );
        CREATE TABLE import_template (id serial PRIMARY KEY, bank_id integer REFERENCES res_bank);
        INSERT INTO res_bank (id) VALUES (1);
        INSERT INTO account_check_bu (bank_id) VALUES (1);
        INSERT INTO import_template (bank_id) VALUES (1);
    """

    def foreign_keys(self):
        return set(
            self.rows(
                "SELECT conrelid::regclass::text, confrelid::regclass::text FROM pg_constraint WHERE contype = 'f'"
            )
        )

    def test_drops_only_the_foreign_keys_of_the_orphan_tables_to_res_bank(self):
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.assertEqual(
            self.foreign_keys(),
            {("res_partner_bank", "res_bank"), ("account_check_bu", "res_partner")},
        )

    def test_keeps_the_data(self):
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.assertEqual(self.rows("SELECT bank_id FROM account_check_bu"), [(1,)])
        self.assertEqual(self.rows("SELECT bank_id FROM import_template"), [(1,)])

    def test_res_bank_can_be_dropped_after(self):
        self.cr.execute("DROP TABLE res_partner_bank")
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.cr.execute("DROP TABLE res_bank")

    def test_second_run_changes_nothing(self):
        drop_foreign_keys.migrate(self.cr, "19.0")
        before = self.foreign_keys()
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.assertEqual(self.foreign_keys(), before)

    def test_only_one_of_the_tables(self):
        self.cr.execute("DROP TABLE account_check_bu")
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.assertEqual(self.foreign_keys(), {("res_partner_bank", "res_bank")})

    def test_nothing_without_res_bank(self):
        self.cr.execute("DROP TABLE res_bank CASCADE")
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.assertEqual(self.foreign_keys(), {("account_check_bu", "res_partner")})

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        drop_foreign_keys.migrate(self.cr, "20.0")
        self.assertIn(("import_template", "res_bank"), self.foreign_keys())

    def test_runs_on_the_jump_to_20(self):
        self.write_context()
        drop_foreign_keys.migrate(self.cr, "19.0")
        self.assertNotIn(("account_check_bu", "res_bank"), self.foreign_keys())
        self.assertNotIn(("import_template", "res_bank"), self.foreign_keys())


if __name__ == "__main__":
    unittest.main()
