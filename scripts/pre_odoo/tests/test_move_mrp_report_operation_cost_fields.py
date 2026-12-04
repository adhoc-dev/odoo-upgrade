"""The xmlid move of ``scripts/pre_odoo/190_200/060-move_mrp_report_operation_cost_fields.py``.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running. The
edge cases of ``reattribute_field_xmlids`` (duplicates, orphans, another field with the same
name) are in ``test_reattribute_customerinfo_fields``.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_move_mrp_report_operation_cost_fields.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "060-move_mrp_report_operation_cost_fields.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s060_move_mrp_report_operation_cost_fields", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


move = _load_script()

FIELDS = ["operation_cost", "unit_operation_cost", "expected_operation_cost_unit"]
MOVED = [(f"field_mrp_report__{name}", "mrp_workorder_hr_account") for name in FIELDS]
NOT_MOVED = [(f"field_mrp_report__{name}", "mrp_account_enterprise") for name in FIELDS]


class TestMoveMrpReportOperationCostFields(OldDatabaseCase):
    TABLES = """
        CREATE TABLE ir_model_fields (id serial PRIMARY KEY, model varchar, name varchar);
        INSERT INTO ir_model_fields (id, model, name) VALUES
            (1, 'mrp.report', 'operation_cost'),
            (2, 'mrp.report', 'unit_operation_cost'),
            (3, 'mrp.report', 'expected_operation_cost_unit');
    """

    def setUp(self):
        super().setUp()
        self.install("mrp_account_enterprise")
        for res_id, name in enumerate(FIELDS, start=1):
            self.xmlid("mrp_account_enterprise", f"field_mrp_report__{name}", "ir.model.fields", res_id)

    def owners(self):
        rows = self.rows("SELECT name, module FROM ir_model_data WHERE name LIKE %s", ("field_mrp_report__%",))
        return sorted(rows)

    def assertOwners(self, expected):
        self.assertEqual(self.owners(), sorted(expected))

    def test_moves_the_xmlids(self):
        move.migrate(self.cr, "19.0")
        self.assertOwners(MOVED)

    def test_moves_them_with_mrp_workorder_hr_account_installed(self):
        self.install("mrp_workorder_hr_account")
        move.migrate(self.cr, "19.0")
        self.assertOwners(MOVED)

    def test_second_run_changes_nothing(self):
        move.migrate(self.cr, "19.0")
        move.migrate(self.cr, "19.0")
        self.assertOwners(MOVED)

    def test_nothing_without_mrp_account_enterprise(self):
        self.cr.execute("UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'mrp_account_enterprise'")
        move.migrate(self.cr, "19.0")
        self.assertOwners(NOT_MOVED)

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        move.migrate(self.cr, "20.0")
        self.assertOwners(NOT_MOVED)

    def test_runs_on_the_jump_to_20(self):
        self.write_context()
        move.migrate(self.cr, "19.0")
        self.assertOwners(MOVED)


if __name__ == "__main__":
    unittest.main()
