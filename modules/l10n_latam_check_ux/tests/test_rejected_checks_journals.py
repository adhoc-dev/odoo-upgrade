"""20.0.1.1.0/post-migration.py, case by case.

The tests create and drop their own Postgres database with the tables the script touches, so
they need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/l10n_latam_check_ux/tests/test_rejected_checks_journals.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_rejected_checks_journals_test")
SCRIPT = os.path.join(REPO, "modules", "l10n_latam_check_ux", "20.0.1.1.0", "post-migration.py")

try:
    import odoo.upgrade  # noqa: E402
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: E402

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402
from odoo.tools import SQL  # noqa: E402


class Cursor:
    """A psycopg2 cursor that takes ``odoo.tools.SQL``, the way Odoo's own cursor does."""

    def __init__(self, cr):
        self._cr = cr

    def execute(self, query, params=None):
        if isinstance(query, SQL):
            query, params, __ = query._sql_tuple
        return self._cr.execute(query, params)

    def __getattr__(self, name):
        return getattr(self._cr, name)


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("l10n_latam_check_ux_post_migration_20_0_1_1_0", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()

NOTE = "diarios_cheques_rechazados_sin_marcar"


class RejectedChecksJournalsCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["dropdb", "--if-exists", TEST_DB], check=True)
        subprocess.run(["createdb", "-E", "UTF8", "-T", "template0", TEST_DB], check=True)
        cls.conn = psycopg2.connect(dbname=TEST_DB)
        cls.conn.autocommit = True

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        subprocess.run(["dropdb", "--if-exists", TEST_DB], check=True)

    def setUp(self):
        self.cr = Cursor(self.conn.cursor())
        self.cr.execute(
            "DROP TABLE IF EXISTS ir_model_data, l10n_latam_check, account_journal, res_company, "
            "oba_upgrade_customer_note"
        )
        self.cr.execute(
            """
            CREATE TABLE res_company (id serial PRIMARY KEY, name varchar NOT NULL);
            CREATE TABLE account_journal (
                id serial PRIMARY KEY,
                name jsonb NOT NULL,
                code varchar NOT NULL,
                type varchar NOT NULL,
                active boolean DEFAULT TRUE,
                company_id integer NOT NULL REFERENCES res_company,
                l10n_latam_rejected_checks boolean
            );
            CREATE TABLE ir_model_data (
                id serial PRIMARY KEY, module varchar, model varchar, name varchar, res_id integer
            );
            CREATE TABLE l10n_latam_check (id serial PRIMARY KEY, current_journal_id integer, check_state varchar);
            INSERT INTO res_company (id, name) VALUES (1, 'Main'), (2, 'Branch');
            """
        )

    def journal(
        self, name, code="CSH2", type="cash", company=1, active=True, xmlid=None, checks=0, state="on_hand"
    ):
        names = name if isinstance(name, dict) else {"en_US": name}
        self.cr.execute(
            "INSERT INTO account_journal (name, code, type, active, company_id) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (json.dumps(names), code, type, active, company),
        )
        journal_id = self.cr.fetchone()[0]
        if xmlid:
            self.cr.execute(
                "INSERT INTO ir_model_data (module, model, name, res_id) VALUES ('account', 'account.journal', %s, %s)",
                (xmlid, journal_id),
            )
        for _check in range(checks):
            self.cr.execute(
                "INSERT INTO l10n_latam_check (current_journal_id, check_state) VALUES (%s, %s)", (journal_id, state)
            )
        return journal_id

    def run_script(self):
        script.migrate(self.cr, "20.0.1.0.0")

    def flagged(self):
        self.cr.execute("SELECT id FROM account_journal WHERE l10n_latam_rejected_checks ORDER BY id")
        return [journal_id for (journal_id,) in self.cr.fetchall()]

    def note(self):
        self.cr.execute("SELECT key, value FROM oba_upgrade_customer_note")
        return dict(self.cr.fetchall())

    def test_chart_journal_is_flagged_also_renamed_or_archived(self):
        chart = self.journal("Cheques de Terceros Rechazados", xmlid="1_rejected_third_party_check")
        renamed = self.journal("Otro nombre", company=2, xmlid="2_rejected_third_party_check")
        archived = self.journal("Rejected Third Party Checks", active=False, xmlid="3_rejected_third_party_check")
        self.run_script()
        self.assertEqual(self.flagged(), [chart, renamed, archived])

    def test_cr99_of_the_15_migration_is_flagged(self):
        migrated = self.journal("Cheques Rechazados", code="CR99")
        self.journal("CR99 that is not cash", code="CR99", type="bank")
        self.run_script()
        self.assertEqual(self.flagged(), [migrated])

    def test_other_xmlids_and_names_are_not_flagged(self):
        self.journal("Cheques de Terceros", code="CSH1", xmlid="1_third_party_check")
        self.journal("E-Cheqs de Terceros Rechazados", code="CSH6", checks=2)
        self.run_script()
        self.assertEqual(self.flagged(), [])

    def test_unflagged_rejected_journal_with_checks_goes_to_the_note(self):
        self.journal("Cheques de Terceros Rechazados", xmlid="1_rejected_third_party_check", checks=3)
        self.journal({"en_US": "E-Cheqs Rejected", "es_AR": "E-Cheqs de Terceros Rechazados"}, code="CSH6", checks=2)
        self.run_script()
        note = self.note()
        self.assertEqual(
            note[NOTE], [{"diario": "E-Cheqs de Terceros Rechazados", "compania": "Main", "cheques": 2}]
        )
        self.assertEqual(note[NOTE + "_total"], 1)

    def test_name_matches_in_any_translation(self):
        self.journal({"en_US": "Bounced", "es_AR": "Cheques rechazados B"}, code="CHR", company=2, checks=1)
        self.run_script()
        self.assertEqual([row["compania"] for row in self.note()[NOTE]], ["Branch"])

    def test_note_leaves_out_what_does_not_need_the_customer(self):
        self.journal("Cheques Rechazados B", code="CHR", checks=0)
        self.journal("Cheques Rechazados archivado", code="CHA", active=False, checks=1)
        self.journal("Rechazo de cheques", code="RC", type="sale", checks=1)
        self.journal("RECHAZOS VISA/MASTER", code="RCHZ", type="bank", checks=1)
        self.journal("Cheques Rechazados", code="CR99", checks=4)
        self.journal("Cheques de Terceros", code="CSH1", checks=5)
        self.run_script()
        self.assertEqual(self.note(), {NOTE: [], NOTE + "_total": 0})

    def check_states(self, journal_id):
        self.cr.execute("SELECT check_state FROM l10n_latam_check WHERE current_journal_id = %s ORDER BY id", (journal_id,))
        return [state for (state,) in self.cr.fetchall()]

    def test_checks_of_a_flagged_journal_are_rejected(self):
        """check_state was computed before any journal was flagged: in portfolio there means rejected."""
        chart = self.journal("Cheques de Terceros Rechazados", xmlid="1_rejected_third_party_check", checks=2)
        migrated = self.journal("Cheques Rechazados", code="CR99", checks=1)
        extra = self.journal("E-Cheqs de Terceros Rechazados", code="CSH6", checks=1)
        portfolio = self.journal("Cheques de Terceros", code="CSH1", xmlid="1_third_party_check", checks=1)
        self.run_script()
        self.assertEqual(self.check_states(chart), ["rejected", "rejected"])
        self.assertEqual(self.check_states(migrated), ["rejected"])
        self.assertEqual(self.check_states(extra), ["on_hand"], "Not flagged: still in portfolio")
        self.assertEqual(self.check_states(portfolio), ["on_hand"])

    def test_returned_check_in_a_flagged_journal_keeps_its_state(self):
        chart = self.journal(
            "Cheques de Terceros Rechazados", xmlid="1_rejected_third_party_check", checks=1, state="returned"
        )
        self.run_script()
        self.assertEqual(self.check_states(chart), ["returned"])

    def test_second_run_changes_nothing(self):
        self.journal("Cheques de Terceros Rechazados", xmlid="1_rejected_third_party_check")
        extra = self.journal("E-Cheqs de Terceros Rechazados", code="CSH6", checks=1)
        self.run_script()
        flagged, note = self.flagged(), self.note()
        self.run_script()
        self.assertEqual(self.flagged(), flagged)
        self.assertEqual(self.note(), note)
        self.assertNotIn(extra, flagged)


if __name__ == "__main__":
    unittest.main()
