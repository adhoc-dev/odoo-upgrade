"""The delete of ``scripts/pre_odoo/190_200/040-drop_followup_amount_residual_column.py``.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_drop_followup_amount_residual_column.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "040-drop_followup_amount_residual_column.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s040_drop_followup_amount_residual_column", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


drop_column = _load_script()

FOLLOWUP, OTHER_REPORT = 17, 30
AMOUNT, OURS, OTHER_REPORT_COLUMN = 67, 87, 90


class TestDropFollowupAmountResidualColumn(OldDatabaseCase):
    TABLES = """
        CREATE TABLE account_report_column (
            id serial PRIMARY KEY, report_id integer, expression_label varchar NOT NULL
        );
    """

    def setUp(self):
        super().setUp()
        self.install("account_reports", "account_accountant_ux")
        self.xmlid("account_reports", "followup_report", "account.report", FOLLOWUP)
        self.cr.execute(
            "INSERT INTO account_report_column (id, report_id, expression_label) VALUES "
            "(%s, %s, 'amount'), (%s, %s, 'amount_residual'), (%s, %s, 'amount_residual')",
            (AMOUNT, FOLLOWUP, OURS, FOLLOWUP, OTHER_REPORT_COLUMN, OTHER_REPORT),
        )
        self.xmlid("account_reports", "followup_report_amount", "account.report.column", AMOUNT)

    def columns(self):
        return [row_id for (row_id,) in self.rows("SELECT id FROM account_report_column ORDER BY id")]

    def test_drops_the_column_without_xmlid(self):
        drop_column.migrate(self.cr, "19.0")
        self.assertEqual(self.columns(), [AMOUNT, OTHER_REPORT_COLUMN])

    def test_keeps_a_column_with_xmlid(self):
        self.xmlid("__export__", "account_report_column_87", "account.report.column", OURS)
        drop_column.migrate(self.cr, "19.0")
        self.assertIn(OURS, self.columns())

    def test_second_run_changes_nothing(self):
        drop_column.migrate(self.cr, "19.0")
        before = self.columns()
        drop_column.migrate(self.cr, "19.0")
        self.assertEqual(self.columns(), before)

    def test_nothing_without_account_reports(self):
        self.cr.execute("UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'account_reports'")
        drop_column.migrate(self.cr, "19.0")
        self.assertIn(OURS, self.columns())

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        drop_column.migrate(self.cr, "20.0")
        self.assertIn(OURS, self.columns())

    def test_runs_on_the_jump_to_20(self):
        self.write_context()
        drop_column.migrate(self.cr, "19.0")
        self.assertNotIn(OURS, self.columns())


if __name__ == "__main__":
    unittest.main()
