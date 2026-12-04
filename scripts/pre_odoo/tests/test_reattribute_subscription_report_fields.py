"""The xmlid reattribution of ``scripts/pre_odoo/190_200/050-reattribute_subscription_report_fields.py``.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running. The
edge cases of ``reattribute_field_xmlids`` (duplicates, orphans, another field with the same
name) are in ``test_reattribute_customerinfo_fields``.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_reattribute_subscription_report_fields.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "050-reattribute_subscription_report_fields.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s050_reattribute_subscription_report_fields", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reattribute = _load_script()

# field -> module that declares it, as in FIELD_OWNERS
OWNERS = {
    "type_id": "sale_order_type",
    "lot_id": "sale_order_lot_selection",
    "product_brand_id": "product_brand",
}
MOVED = [(OWNERS[field],) for field in sorted(OWNERS)]
UNTOUCHED = [("sale_subscription",)] * len(OWNERS)


class TestReattributeSubscriptionReportFields(OldDatabaseCase):
    TABLES = """
        CREATE TABLE ir_model_fields (id serial PRIMARY KEY, model varchar, name varchar);
        INSERT INTO ir_model_fields (id, model, name) VALUES
            (1, 'sale.subscription.report', 'lot_id'),
            (2, 'sale.subscription.report', 'product_brand_id'),
            (3, 'sale.subscription.report', 'type_id');
    """

    def setUp(self):
        super().setUp()
        self.install("sale_subscription", *OWNERS.values())
        for res_id, field in enumerate(sorted(OWNERS), start=1):
            self.xmlid("sale_subscription", "field_sale_subscription_report__%s" % field, "ir.model.fields", res_id)

    def owners(self):
        return self.rows(
            "SELECT module FROM ir_model_data WHERE name LIKE %s ORDER BY name", ("field_sale_subscription_report__%",)
        )

    def test_reattributes_the_three_fields(self):
        reattribute.migrate(self.cr, "19.0")
        self.assertEqual(self.owners(), MOVED)

    def test_second_run_changes_nothing(self):
        reattribute.migrate(self.cr, "19.0")
        reattribute.migrate(self.cr, "19.0")
        self.assertEqual(self.owners(), MOVED)

    def test_skips_a_field_without_xmlid(self):
        self.cr.execute("DELETE FROM ir_model_data WHERE name = 'field_sale_subscription_report__lot_id'")
        reattribute.migrate(self.cr, "19.0")
        self.assertEqual(self.owners(), [("product_brand",), ("sale_order_type",)])

    def test_nothing_without_sale_subscription(self):
        self.cr.execute("UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'sale_subscription'")
        reattribute.migrate(self.cr, "19.0")
        self.assertEqual(self.owners(), UNTOUCHED)

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        reattribute.migrate(self.cr, "20.0")
        self.assertEqual(self.owners(), UNTOUCHED)

    def test_runs_on_the_jump_to_20(self):
        self.write_context()
        reattribute.migrate(self.cr, "19.0")
        self.assertEqual(self.owners(), MOVED)


if __name__ == "__main__":
    unittest.main()
