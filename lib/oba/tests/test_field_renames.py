"""Tests for ``apply_field_renames``: which catalog entries it applies, for which jump, and that
a catalog it cannot read does not stop the upgrade.

The catalog and ``util.update_field_usage`` are replaced by fakes, so no database is needed;
upgrade-util has to be importable:

    /home/odoo/venv/bin/python lib/oba/tests/test_field_renames.py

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

from oba import apply_field_renames, field_renames  # noqa: E402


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
}
RENAMES_TO_18 = [
    mock.call(mock.ANY, "account.invoice.report", "price_subtotal_ic", "price_subtotal_currency"),
    mock.call(mock.ANY, "account.move", "computed_currency_rate", "inverse_invoice_currency_rate"),
]


class TestApplyFieldRenames(unittest.TestCase):
    def setUp(self):
        env = {"MYSCRIPT_FROM_VERSION": "17.0", "MYSCRIPT_TO_VERSION": "18.0"}
        for patch in (
            mock.patch.dict(os.environ, env),
            mock.patch.object(field_renames, "_get_version_changes", return_value=CATALOG),
            mock.patch.object(field_renames.util, "update_field_usage"),
            mock.patch.object(field_renames, "log_message"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.cr = mock.MagicMock()
        self.get_changes = field_renames._get_version_changes
        self.update = field_renames.util.update_field_usage

    def test_applies_only_valid_field_renames_of_the_jump(self):
        apply_field_renames(self.cr, "17.0.1.3")
        self.get_changes.assert_called_once_with("17.0", "18.0")
        self.assertEqual(self.update.call_args_list, RENAMES_TO_18)

    def test_target_version_picks_its_entries(self):
        with mock.patch.dict(os.environ, {"MYSCRIPT_FROM_VERSION": "18.0", "MYSCRIPT_TO_VERSION": "19.0"}):
            apply_field_renames(self.cr, "18.0.1.3")
        self.update.assert_called_once_with(self.cr, "purchase.order.line", "delivery_status", "receipt_status")

    def test_unreadable_or_malformed_catalog_applies_nothing(self):
        for broken in (OSError("catalog down"), None):
            self.get_changes.side_effect = broken
            self.get_changes.return_value = ["not", "a", "dict"]
            with self.subTest(broken=broken), self.assertLogs(field_renames._logger, "ERROR"):
                apply_field_renames(self.cr, "17.0.1.3")
        self.update.assert_not_called()

    def test_a_failing_rename_is_reported_and_the_rest_still_run(self):
        self.update.side_effect = [ValueError("no such model"), None]
        apply_field_renames(self.cr, "17.0.1.3")
        self.assertEqual(self.update.call_args_list, RENAMES_TO_18)
        self.assertEqual(self.cr.savepoint.call_count, 2)
        field_renames.log_message.assert_called_once()
        self.assertEqual(field_renames.log_message.call_args.args[2], "warning")

    def test_all_renames_failing_is_an_error(self):
        self.update.side_effect = ValueError("upgrade-util changed")
        apply_field_renames(self.cr, "17.0.1.3")
        types = [call.args[2] for call in field_renames.log_message.call_args_list]
        self.assertEqual(types, ["warning", "warning", "error"])


if __name__ == "__main__":
    unittest.main()
