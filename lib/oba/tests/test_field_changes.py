"""Tests for ``apply_field_changes``: which catalog entries it applies, for which jump, that
a catalog it cannot read does not stop the upgrade, and how a replace rewrites export columns.

The catalog, ``util.update_field_usage`` and the replace on the database are replaced by fakes,
so no database is needed; upgrade-util has to be importable:

    /home/odoo/venv/bin/python lib/oba/tests/test_field_changes.py

``ODOO_PATH`` points them at another checkout.
"""

import os
import sys
import unittest
from unittest import mock

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
LIB = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, ODOO_PATH)
sys.path.insert(0, LIB)

from oba import apply_field_changes, field_changes  # noqa: E402


def change(major, model, old, new, change_type="rename", model_type="field"):
    return {
        "major_version_id": major,
        "change_type": change_type,
        "model_type": model_type,
        "model": model,
        "old_name": old,
        "new_name": new,
    }


CATALOG = {
    "1": change("18.0", "account.invoice.report", "price_subtotal_ic", "price_subtotal_currency"),
    "2": change("19.0", "purchase.order.line", "delivery_status", "receipt_status"),
    "3": change("18.0", "stock.picking", "vouchers", False, change_type="remove"),
    "4": change("18.0", "res.partner", "x", "y", model_type="model"),
    "5": change("18.0", "account.payment", "check_id", "new_check_ids,move_check_ids"),
    "6": change("18.0", "account.tax", "jurisdiction_code", "l10n_ar_state_id.jurisdiction_code"),
    "malformed": None,
    "7": change("18.0", "account.move", "computed_currency_rate", "inverse_invoice_currency_rate"),
    "8": change("18.0", "stock.move", "vouchers", "picking_id.l10n_ar_delivery_guide_number", change_type="replace"),
    "9": change("18.0", "stock.move", "vouchers", "picking_id/l10n_ar_delivery_guide_number", change_type="replace"),
}
RENAMES_TO_18 = [
    mock.call(mock.ANY, "account.invoice.report", "price_subtotal_ic", "price_subtotal_currency"),
    mock.call(mock.ANY, "account.move", "computed_currency_rate", "inverse_invoice_currency_rate"),
]
REPLACES_TO_18 = [mock.call(mock.ANY, "stock.move", "vouchers", "picking_id.l10n_ar_delivery_guide_number")]
Part = field_changes.util.FieldsPathPart


class TestApplyFieldRenames(unittest.TestCase):
    def setUp(self):
        env = {"MYSCRIPT_FROM_VERSION": "17.0", "MYSCRIPT_TO_VERSION": "18.0"}
        for patch in (
            mock.patch.dict(os.environ, env),
            mock.patch.object(field_changes, "_get_version_changes", return_value=CATALOG),
            mock.patch.object(field_changes.util, "update_field_usage"),
            mock.patch.object(field_changes, "_path_exists", return_value=True),
            mock.patch.object(field_changes, "_replace_field_usage"),
            mock.patch.object(field_changes, "log_message"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.cr = mock.MagicMock()
        self.get_changes = field_changes._get_version_changes
        self.update = field_changes.util.update_field_usage
        self.replace = field_changes._replace_field_usage

    def test_applies_only_valid_field_changes_of_the_jump(self):
        apply_field_changes(self.cr, "17.0.1.3")
        self.get_changes.assert_called_once_with("17.0", "18.0")
        self.assertEqual(self.update.call_args_list, RENAMES_TO_18)
        self.assertEqual(self.replace.call_args_list, REPLACES_TO_18)

    def test_replace_skipped_where_the_new_path_does_not_exist(self):
        field_changes._path_exists.return_value = False
        apply_field_changes(self.cr, "17.0.1.3")
        field_changes._path_exists.assert_called_once_with(self.cr, "stock.move", "picking_id.l10n_ar_delivery_guide_number")
        self.replace.assert_not_called()
        field_changes.log_message.assert_not_called()

    def test_target_version_picks_its_entries(self):
        with mock.patch.dict(os.environ, {"MYSCRIPT_FROM_VERSION": "18.0", "MYSCRIPT_TO_VERSION": "19.0"}):
            apply_field_changes(self.cr, "18.0.1.3")
        self.update.assert_called_once_with(self.cr, "purchase.order.line", "delivery_status", "receipt_status")

    def test_unreadable_or_malformed_catalog_applies_nothing(self):
        for broken in (OSError("catalog down"), None):
            self.get_changes.side_effect = broken
            self.get_changes.return_value = ["not", "a", "dict"]
            with self.subTest(broken=broken), self.assertLogs(field_changes._logger, "ERROR"):
                apply_field_changes(self.cr, "17.0.1.3")
        self.update.assert_not_called()

    def test_a_failing_rename_is_reported_and_the_rest_still_run(self):
        self.update.side_effect = [ValueError("no such model"), None]
        apply_field_changes(self.cr, "17.0.1.3")
        self.assertEqual(self.update.call_args_list, RENAMES_TO_18)
        self.assertEqual(self.cr.savepoint.call_count, 3)
        field_changes.log_message.assert_called_once()
        self.assertEqual(field_changes.log_message.call_args.args[2], "warning")

    def test_all_changes_failing_is_an_error(self):
        self.update.side_effect = ValueError("upgrade-util changed")
        self.replace.side_effect = ValueError("upgrade-util changed")
        apply_field_changes(self.cr, "17.0.1.3")
        types = [call.args[2] for call in field_changes.log_message.call_args_list]
        self.assertEqual(types, ["warning", "warning", "warning", "error"])


class TestReplaceExportPaths(unittest.TestCase):
    """The pure part of a replace on export columns: which path a line gets, and which lines go."""

    def test_export_path(self):
        guide = "l10n_ar_delivery_guide_number"
        picking_vouchers = Part("stock.picking", "vouchers", None)
        move_picking = Part("stock.move", "picking_id", "stock.picking")
        voucher_ids = Part("stock.picking", "voucher_ids", "stock.voucher")
        cases = [
            # (column, resolved path, model, old, new, expected)
            ("vouchers", [picking_vouchers], "stock.picking", "vouchers", guide, guide),
            ("picking_id/vouchers", [move_picking, picking_vouchers], "stock.picking", "vouchers", guide,
             "picking_id/" + guide),
            ("voucher_ids/name", [voucher_ids, Part("stock.voucher", "name", None)], "stock.picking",
             "voucher_ids.name", guide, guide),
            ("vouchers", [Part("stock.move", "vouchers", None)], "stock.move", "vouchers", "picking_id." + guide,
             "picking_id/" + guide),
            # stock.move has its own `vouchers`: an entry of stock.picking does not touch it.
            ("vouchers", [Part("stock.move", "vouchers", None)], "stock.picking", "vouchers", guide, None),
            # A path that no longer resolves is left to the export templates upgrade line.
            ("picking_id/vouchers", [move_picking], "stock.picking", "vouchers", guide, None),
        ]
        for column, resolved, model, old, new, expected in cases:
            with self.subTest(column=column, model=model):
                self.assertEqual(
                    field_changes._replaced_export_path(column.split("/"), resolved, model, old.split("."), new.split(".")),
                    expected,
                )

    def test_a_template_keeps_one_column_per_path(self):
        lines = [(1, 10, "guide"), (2, 10, "guide"), (3, 11, "guide"), (4, 12, "guide")]
        renamed, dropped = field_changes._plan_export_lines(lines, [(11, "guide"), (12, "other")])
        self.assertEqual(renamed, {1: "guide", 4: "guide"})
        self.assertEqual(dropped, [2, 3])


if __name__ == "__main__":
    unittest.main()
