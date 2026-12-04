"""The module renames of ``scripts/pre_odoo/190_200/070-module_renames.py``.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running. The
edge cases of ``rename_modules`` (the new name already there, installed or not) are in
``test_module_renames``.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_module_renames_to_20.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "070-module_renames.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s070_module_renames", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


renames = _load_script()

RENAMED = [
    ("base", "module_account_direct_debit_custom"),
    ("account_direct_debit_custom", "view_batch_payment_form_inherit"),
]
NOT_RENAMED = [
    ("base", "module_account_direct_debit"),
    ("account_direct_debit", "view_batch_payment_form_inherit"),
]


class TestModuleRenamesTo20(OldDatabaseCase):
    TABLES = """
        CREATE TABLE ir_module_module_dependency (id serial PRIMARY KEY, module_id integer, name varchar);
    """

    def setUp(self):
        super().setUp()
        self.install("account_direct_debit", "l10n_ar_account_direct_debit")
        self.xmlid("base", "module_account_direct_debit", "ir.module.module", 1)
        self.xmlid("account_direct_debit", "view_batch_payment_form_inherit", "ir.ui.view", 10)
        self.cr.execute(
            """
            INSERT INTO ir_module_module_dependency (module_id, name)
            SELECT id, 'account_direct_debit' FROM ir_module_module WHERE name = 'l10n_ar_account_direct_debit'
            """
        )

    def modules(self):
        return sorted(name for (name,) in self.rows("SELECT name FROM ir_module_module"))

    def xmlids(self):
        return self.rows("SELECT module, name FROM ir_model_data ORDER BY id")

    def test_renames_on_the_jump_to_20(self):
        self.write_context()
        renames.migrate(self.cr, "19.0")
        self.assertEqual(self.modules(), ["account_direct_debit_custom", "l10n_ar_account_direct_debit"])
        self.assertEqual(self.xmlids(), RENAMED)
        self.assertEqual(self.rows("SELECT name FROM ir_module_module_dependency"), [("account_direct_debit_custom",)])

    def test_renames_on_a_request_that_follows_another(self):
        self.write_context(from_version="19.0", to_version="20.0", is_first_in_series=False)
        renames.migrate(self.cr, "19.0")
        self.assertEqual(self.xmlids(), RENAMED)

    def test_renames_without_a_request_context(self):
        renames.migrate(self.cr, "19.0")
        self.assertEqual(self.xmlids(), RENAMED)

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        renames.migrate(self.cr, "20.0")
        self.assertEqual(self.xmlids(), NOT_RENAMED)


if __name__ == "__main__":
    unittest.main()
