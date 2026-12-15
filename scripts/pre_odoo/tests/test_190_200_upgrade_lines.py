"""The scripts of ``scripts/pre_odoo/190_200``, case by case.

Same setup as ``test_always_upgrade_lines.py``: each case builds the tables the script
touches in a Postgres database of its own, so no Odoo runs.

    /home/odoo/venv/bin/python scripts/pre_odoo/tests/test_190_200_upgrade_lines.py
"""

import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_always_upgrade_lines import REPO, OldDatabaseCase  # noqa: E402

SCRIPTS = os.path.join(REPO, "scripts", "pre_odoo", "190_200")


def _load_script(filename):
    """Load a script by path: the folder is not a package and the name starts with a digit."""
    name = "s" + filename[:-3].replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


followup_levels = _load_script("030-backup_followup_levels.py")
followup_move_lines = _load_script("031-backup_followup_move_lines.py")
field_labels = _load_script("020-backup_sale_order_type_field_labels.py")


class TestBackupFollowupLevels(OldDatabaseCase):
    TABLES = """
        CREATE TABLE res_partner (id integer PRIMARY KEY, lang varchar);
        CREATE TABLE res_company (id integer PRIMARY KEY, partner_id integer);
        CREATE TABLE account_followup_followup_line (
            id integer PRIMARY KEY, company_id integer, name jsonb, delay integer,
            auto_execute boolean, send_email boolean, send_sms boolean, create_activity boolean,
            mail_template_id integer, sms_template_id integer, join_invoices boolean,
            -- Last, and only here: the INSERT of setUp is positional and would shift.
            activity_type_id integer, activity_summary varchar, activity_note text,
            activity_default_responsible_type varchar
        );
        CREATE TABLE account_followup_followup_line_res_users_rel (
            account_followup_followup_line_id integer, res_users_id integer
        );
        CREATE TABLE account_move_line (id serial PRIMARY KEY, followup_line_id integer, date date);
    """

    def setUp(self):
        super().setUp()
        self.cr.execute(
            """
            INSERT INTO res_partner VALUES (1, 'es_AR'), (2, NULL);
            INSERT INTO res_company VALUES (1, 1), (2, 2);
            INSERT INTO account_followup_followup_line VALUES
                (1, 1, '{"en_US": "First", "es_AR": "Primero"}', 15, true, true, false, false, 7, NULL, true),
                (2, 1, '{"en_US": "Second"}', 30, false, true, true, true, 8, 9, false),
                (3, 2, '{"fr_FR": "Troisième"}', 10, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
            INSERT INTO account_followup_followup_line_res_users_rel VALUES (2, 5), (2, 6);
            INSERT INTO account_move_line (followup_line_id, date) VALUES
                (1, CURRENT_DATE - 10), (2, CURRENT_DATE - 200), (NULL, CURRENT_DATE);
            """
        )

    def backup(self):
        return self.rows(
            """
            SELECT id, company_id, name, delay, auto_execute, send_email, send_sms, create_activity,
                   mail_template_id, sms_template_id, join_invoices, followers, used
              FROM account_followup_followup_line_bu ORDER BY id
            """
        )

    def test_backs_up_what_20_drops_and_whether_each_level_was_used(self):
        self.install("account_followup")
        self.write_context()
        followup_levels.migrate(self.cr, "19.0")
        self.assertEqual(
            self.backup(),
            [
                # The name in the language of the company, used in the last 180 days.
                (1, 1, "Primero", 15, True, True, False, False, 7, None, True, 0, True),
                # No translation in that language: English. Used 200 days ago: not used.
                (2, 1, "Second", 30, False, True, True, True, 8, 9, False, 2, False),
                # No language and no English: whatever it has. NULL booleans as false.
                (3, 2, "Troisième", 10, False, False, False, False, None, None, False, 0, False),
            ],
        )

    def test_backs_up_the_activity_fields_of_each_level(self):
        """The pass deletes the manual levels, so this is the only copy left of them.

        Without these four, a level that in 19.0 only scheduled an activity comes back
        empty when end-230-followup_levels.py restores it.
        """
        self.cr.execute(
            """
            UPDATE account_followup_followup_line
               SET activity_type_id = 4, activity_summary = 'Llamar al cliente',
                   activity_note = 'Reclamar el saldo', activity_default_responsible_type = 'followup'
             WHERE id = 2
            """
        )
        self.install("account_followup")
        self.write_context()
        followup_levels.migrate(self.cr, "19.0")
        self.assertEqual(
            self.rows(
                """
                SELECT id, activity_type_id, activity_summary, activity_note,
                       activity_default_responsible_type
                  FROM account_followup_followup_line_bu ORDER BY id
                """
            ),
            [
                (1, None, None, None, None),
                (2, 4, "Llamar al cliente", "Reclamar el saldo", "followup"),
                (3, None, None, None, None),
            ],
        )

    def test_second_run_backs_up_the_same(self):
        self.install("account_followup")
        followup_levels.migrate(self.cr, "19.0")
        first = self.backup()
        followup_levels.migrate(self.cr, "19.0")
        self.assertEqual(self.backup(), first)

    def test_without_the_followers_table(self):
        self.cr.execute("DROP TABLE account_followup_followup_line_res_users_rel")
        self.install("account_followup")
        followup_levels.migrate(self.cr, "19.0")
        self.assertEqual([row[11] for row in self.backup()], [0, 0, 0])

    def test_drops_an_old_backup_without_account_followup(self):
        self.install("account_followup")
        followup_levels.migrate(self.cr, "19.0")
        self.cr.execute("DELETE FROM ir_module_module")
        followup_levels.migrate(self.cr, "19.0")
        self.assertEqual(self.rows("SELECT to_regclass('account_followup_followup_line_bu')"), [(None,)])

    def test_nothing_on_an_upgrade_to_19(self):
        self.install("account_followup")
        self.write_context(from_version="18.0", to_version="19.0")
        followup_levels.migrate(self.cr, "18.0")
        self.assertEqual(self.rows("SELECT to_regclass('account_followup_followup_line_bu')"), [(None,)])


class TestBackupFollowupMoveLines(OldDatabaseCase):
    """031-backup_followup_move_lines.py: where each item stood in the dunning.

    The pass deletes the levels that were not automatic and leaves the items that were on
    one with followup_line_id NULL. Nothing else in the database says it, so without this
    backup an invoice of a restored level never gets last_auto_reminder again.
    """

    TABLES = """
        CREATE TABLE account_move_line (id serial PRIMARY KEY, followup_line_id integer);
    """

    def setUp(self):
        super().setUp()
        self.cr.execute(
            """
            INSERT INTO account_move_line (id, followup_line_id) VALUES
                (1, 7), (2, NULL), (3, 7), (4, 11);
            """
        )

    def backup(self):
        return self.rows("SELECT id, followup_line_id FROM account_move_line_followup_bu ORDER BY id")

    def test_backs_up_only_the_items_that_are_on_a_level(self):
        self.install("account_followup")
        self.write_context()
        followup_move_lines.migrate(self.cr, "19.0")
        # The item without a level is not backed up: on the other side it has nothing to recover.
        self.assertEqual(self.backup(), [(1, 7), (3, 7), (4, 11)])

    def test_second_run_backs_up_the_same(self):
        self.install("account_followup")
        self.write_context()
        followup_move_lines.migrate(self.cr, "19.0")
        before = self.backup()
        followup_move_lines.migrate(self.cr, "19.0")
        self.assertEqual(self.backup(), before)

    def test_nothing_without_account_followup(self):
        """A database that never used follow-up has no levels to restore either."""
        self.write_context()
        followup_move_lines.migrate(self.cr, "19.0")
        self.assertEqual(self.rows("SELECT to_regclass('account_move_line_followup_bu')"), [(None,)])


class TestBackupSaleOrderTypeFieldLabels(OldDatabaseCase):
    TABLES = """
        CREATE TABLE ir_model_fields (id serial PRIMARY KEY, model varchar, name varchar, field_description jsonb);
        INSERT INTO ir_model_fields (model, name, field_description) VALUES
            ('account.move', 'checked', '{"en_US": "Reviewed", "es_AR": "Revisado"}'),
            ('sale.order', 'require_payment', '{"en_US": "Online Payment", "es_419": "Pago en línea"}'),
            ('account.move', 'ref', '{"en_US": "Reference"}'),
            ('res.partner', 'name', '{"en_US": "Name", "es_AR": "Nombre"}');
    """

    def backup(self):
        return self.rows("SELECT model, name, label FROM sale_order_type_automation_field_label_bu ORDER BY model, name")

    def test_backs_up_the_label_of_the_fields_of_the_two_models(self):
        self.install("sale_order_type_automation")
        self.write_context()
        field_labels.migrate(self.cr, "19.0")
        self.assertEqual(
            self.backup(),
            [
                # Spanish first, then English; other models are left out.
                ("account.move", "checked", "Revisado"),
                ("account.move", "ref", "Reference"),
                ("sale.order", "require_payment", "Pago en línea"),
            ],
        )

    def test_second_run_backs_up_the_same(self):
        self.install("sale_order_type_automation")
        self.write_context()
        field_labels.migrate(self.cr, "19.0")
        before = self.backup()
        field_labels.migrate(self.cr, "19.0")
        self.assertEqual(self.backup(), before)

    def test_nothing_without_sale_order_type_automation(self):
        self.write_context()
        field_labels.migrate(self.cr, "19.0")
        self.assertEqual(self.rows("SELECT to_regclass('sale_order_type_automation_field_label_bu')"), [(None,)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
