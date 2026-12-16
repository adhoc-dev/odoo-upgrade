"""The xmlids that ``scripts/pre_odoo/190_200/100-stock_book_fields_to_stock_voucher.py`` moves.

Same harness as ``test_always_upgrade_lines``: an own Postgres database, no Odoo running.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_stock_book_fields_to_stock_voucher.py
"""

import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(REPO, "scripts", "pre_odoo", "190_200", "100-stock_book_fields_to_stock_voucher.py")

sys.path.insert(0, HERE)

from test_always_upgrade_lines import OldDatabaseCase  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("s100_stock_book_fields_to_stock_voucher", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


move_xmlids = _load_script()


class TestStockBookFieldsToStockVoucher(OldDatabaseCase):
    TABLES = """
        CREATE TABLE ir_model_fields (id serial PRIMARY KEY, model varchar, name varchar);
        INSERT INTO ir_model_fields (id, model, name) VALUES
            (1, 'stock.book', 'name'),
            (2, 'stock.book', 'report_signature_section'),
            (3, 'stock.book', 'l10n_ar_cai'),
            (4, 'stock.picking.type', 'l10n_ar_document_type_id');
    """

    def setUp(self):
        super().setUp()
        self.install("l10n_ar_stock")
        self.xmlid("stock_voucher", "field_stock_book__name", "ir.model.fields", 1)
        self.xmlid("l10n_ar_stock", "field_stock_book__report_signature_section", "ir.model.fields", 2)
        self.xmlid("l10n_ar_stock", "field_stock_book__l10n_ar_cai", "ir.model.fields", 3)
        # Declared by the l10n_ar_stock of Odoo: it stays.
        self.xmlid("l10n_ar_stock", "field_stock_picking_type__l10n_ar_document_type_id", "ir.model.fields", 4)

    def modules(self):
        return dict(self.rows("SELECT name, module FROM ir_model_data"))

    def test_moves_only_the_stock_book_fields(self):
        move_xmlids.migrate(self.cr, "19.0")
        self.assertEqual(
            self.modules(),
            {
                "field_stock_book__name": "stock_voucher",
                "field_stock_book__report_signature_section": "stock_voucher",
                "field_stock_book__l10n_ar_cai": "stock_voucher",
                "field_stock_picking_type__l10n_ar_document_type_id": "l10n_ar_stock",
            },
        )

    def test_keeps_the_fields(self):
        move_xmlids.migrate(self.cr, "19.0")
        self.assertEqual(self.rows("SELECT count(*) FROM ir_model_fields"), [(4,)])

    def test_second_run_changes_nothing(self):
        move_xmlids.migrate(self.cr, "19.0")
        before = self.modules()
        move_xmlids.migrate(self.cr, "19.0")
        self.assertEqual(self.modules(), before)

    def test_nothing_on_another_jump(self):
        self.write_context(from_version="20.0", to_version="21.0")
        move_xmlids.migrate(self.cr, "20.0")
        self.assertEqual(self.modules()["field_stock_book__l10n_ar_cai"], "l10n_ar_stock")

    def test_nothing_without_l10n_ar_stock(self):
        self.cr.execute("DELETE FROM ir_module_module")
        move_xmlids.migrate(self.cr, "19.0")
        self.assertEqual(self.modules()["field_stock_book__l10n_ar_cai"], "l10n_ar_stock")

    def test_runs_on_the_jump_to_20(self):
        self.write_context()
        move_xmlids.migrate(self.cr, "19.0")
        self.assertEqual(self.modules()["field_stock_book__l10n_ar_cai"], "stock_voucher")


if __name__ == "__main__":
    unittest.main()
