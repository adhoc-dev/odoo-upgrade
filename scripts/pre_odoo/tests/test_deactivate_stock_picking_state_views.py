"""The views of ``scripts/pre_odoo/190_200/080-deactivate_stock_picking_state_views.py``.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_deactivate_stock_picking_state_views.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "080-deactivate_stock_picking_state_views.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s080_deactivate_stock_picking_state_views", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deactivate = _load_script()

ALL_ACTIVE = [(1, True), (2, True), (3, True)]
MODULE_VIEWS_OFF = [(1, False), (2, False), (3, True)]


class TestDeactivateStockPickingStateViews(OldDatabaseCase):
    TABLES = """
        CREATE TABLE ir_ui_view (id serial PRIMARY KEY, active boolean);
        INSERT INTO ir_ui_view (id, active) VALUES (1, true), (2, true), (3, true);
    """

    def setUp(self):
        super().setUp()
        self.install("stock_picking_state")
        self.xmlid("stock_picking_state", "view_picking_form", "ir.ui.view", 1)
        self.xmlid("stock_picking_state", "vpicktree", "ir.ui.view", 2)
        self.xmlid("stock", "view_picking_form", "ir.ui.view", 3)

    def views(self):
        return self.rows("SELECT id, active FROM ir_ui_view ORDER BY id")

    def test_deactivates_only_the_views_of_the_module(self):
        deactivate.migrate(self.cr, "19.0")
        self.assertEqual(self.views(), MODULE_VIEWS_OFF)

    def test_second_run_changes_nothing(self):
        deactivate.migrate(self.cr, "19.0")
        deactivate.migrate(self.cr, "19.0")
        self.assertEqual(self.views(), MODULE_VIEWS_OFF)

    def test_nothing_without_the_module_installed(self):
        self.cr.execute("UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'stock_picking_state'")
        deactivate.migrate(self.cr, "19.0")
        self.assertEqual(self.views(), ALL_ACTIVE)

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        deactivate.migrate(self.cr, "20.0")
        self.assertEqual(self.views(), ALL_ACTIVE)

    def test_runs_on_the_jump_to_20(self):
        self.write_context()
        deactivate.migrate(self.cr, "19.0")
        self.assertEqual(self.views(), MODULE_VIEWS_OFF)


if __name__ == "__main__":
    unittest.main()
