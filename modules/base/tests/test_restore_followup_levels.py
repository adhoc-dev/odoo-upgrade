"""The restore half of ``end-230-followup_levels.py``, case by case.

The pass of Odoo deletes every follow-up level that was not automatic and leaves the
journal items that were on one without a level. These tests cover what the script does
about that, before the rule of the PO runs on top: the levels come back with their id and
the items get their level again.

Only the SQL half is covered here. Turning the switch on and off, copying the levels to a
branch and the customer note go through the ORM (``util.env(cr)``), which needs a registry:
those are checked by the declarative test of runbot, ``modules/base/tests/expected_200.py``.

The tests create and drop their own Postgres database with the tables the script touches,
so they need no Odoo running, only importable.

    /home/odoo/venv/bin/python modules/base/tests/test_restore_followup_levels.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import importlib.util
import os
import subprocess
import sys
import unittest
from contextlib import contextmanager
from unittest import mock

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_restore_followup_levels_test")
SCRIPT = os.path.join(REPO, "modules", "base", "0.0.0", "end-230-followup_levels.py")

try:
    import odoo.upgrade  # noqa: F401
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: F401

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402
from odoo.tools import SQL  # noqa: E402

from oba.output import TABLE as OUTPUT  # noqa: E402


def _load_script():
    """Load the script by path: a version folder is not a package and the name has a dash."""
    spec = importlib.util.spec_from_file_location("end_230_followup_levels", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()

SCHEMA = """
    CREATE TABLE res_company (id integer PRIMARY KEY, name varchar);
    CREATE TABLE mail_template (id integer PRIMARY KEY);
    CREATE TABLE sms_template (id integer PRIMARY KEY);
    CREATE TABLE mail_activity_type (id integer PRIMARY KEY);
    CREATE TABLE account_followup_followup_line (
        id serial PRIMARY KEY,
        company_id integer NOT NULL REFERENCES res_company (id),
        delay integer,
        mail_template_id integer REFERENCES mail_template (id),
        sms_template_id integer REFERENCES sms_template (id),
        activity_type_id integer REFERENCES mail_activity_type (id),
        create_uid integer,
        write_uid integer,
        activity_summary varchar,
        activity_default_responsible_type varchar NOT NULL,
        activity_note text,
        send_email boolean,
        send_sms boolean,
        create_activity boolean,
        create_date timestamp,
        write_date timestamp,
        CONSTRAINT account_followup_followup_line_days_uniq UNIQUE (company_id, delay)
    );
    CREATE TABLE account_move_line (
        id integer PRIMARY KEY,
        followup_line_id integer REFERENCES account_followup_followup_line (id)
    );
    CREATE TABLE account_followup_followup_line_bu (
        id integer PRIMARY KEY, company_id integer, name varchar, delay integer,
        auto_execute boolean, send_email boolean, send_sms boolean, create_activity boolean,
        activity_type_id integer, activity_summary varchar, activity_note text,
        activity_default_responsible_type varchar,
        mail_template_id integer, sms_template_id integer, join_invoices boolean,
        followers integer, used boolean
    );
    CREATE TABLE account_move_line_followup_bu (id integer PRIMARY KEY, followup_line_id integer);
    CREATE TABLE {output} (
        id serial PRIMARY KEY, kind varchar NOT NULL, payload jsonb NOT NULL
    );
""".format(output=OUTPUT)

# What the old database had, and what the pass left behind:
#   1  manual, sent a mail            -> deleted
#   2  automatic                      -> survives, with its id
#   3  manual, only scheduled an activity, with its summary and type  -> deleted
#   4  manual, with a mail template that the pass also deleted        -> deleted
FIXTURE = """
    INSERT INTO res_company VALUES (1, 'Matriz'), (2, 'Otra');
    INSERT INTO mail_template VALUES (7);
    INSERT INTO mail_activity_type VALUES (4);

    INSERT INTO account_followup_followup_line_bu VALUES
        (1, 1, 'Aviso previo', -10, false, true, false, false,
         NULL, NULL, NULL, NULL, 7, NULL, true, 0, true),
        (2, 1, 'Reclamo automático', 11, true, true, false, false,
         NULL, NULL, NULL, NULL, 7, NULL, true, 0, true),
        (3, 1, 'Llamado', 12, false, false, false, true,
         4, 'Llamar al cliente', 'Reclamar el saldo', 'followup', NULL, NULL, true, 0, false),
        (4, 2, 'Reclamo manual', 5, false, true, false, false,
         NULL, NULL, NULL, NULL, 99, NULL, true, 0, false);

    INSERT INTO account_followup_followup_line
        (id, company_id, delay, mail_template_id, send_email, activity_default_responsible_type)
        VALUES (2, 1, 11, 7, true, 'followup');
    -- Below the ids that come back: without _sync_sequence the next create collides with 3.
    SELECT setval('account_followup_followup_line_id_seq', 2);

    INSERT INTO account_move_line (id, followup_line_id) VALUES
        (10, NULL), (11, 2), (12, NULL), (13, NULL);
    INSERT INTO account_move_line_followup_bu VALUES (10, 1), (11, 2), (12, 4);
"""


class Cursor:
    """A psycopg2 cursor with what the migration cursor has: ``SQL`` objects and savepoints.

    Both halves already exist in this folder — the ``SQL`` one in test_partner_state_fields,
    the savepoint in test_check_preprinted_remito_templates — and this script needs the two.
    It unwraps with ``code``/``params``, the public pair, and not with the private tuple the
    other one reads: that attribute is not in the SQL of 19, where these tests also run.
    The savepoint only has to behave on the way out: the connection is in autocommit, so a
    statement that fails does not poison the ones after it, same as a real savepoint.
    """

    def __init__(self, cr):
        self._cr = cr

    def execute(self, query, params=None):
        if isinstance(query, SQL):
            query, params = query.code, query.params
        return self._cr.execute(query, params)

    @contextmanager
    def savepoint(self):
        yield self

    def __getattr__(self, name):
        return getattr(self._cr, name)


class RestoreFollowupLevelsCase(unittest.TestCase):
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
        self.cr.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        self.cr.execute(SCHEMA)
        self.cr.execute(FIXTURE)
        # The script only reaches the ORM to drop its cache after restoring.
        self.env = mock.Mock()

    def rows(self, query, params=None):
        self.cr.execute(query, params)
        return self.cr.fetchall()

    def levels(self):
        return self.rows(
            """
            SELECT id, company_id, delay, send_email, create_activity, mail_template_id,
                   activity_type_id, activity_summary, activity_default_responsible_type
              FROM account_followup_followup_line ORDER BY id
            """
        )

    def items(self):
        return self.rows("SELECT id, followup_line_id FROM account_move_line ORDER BY id")

    def logs(self):
        self.cr.execute("SELECT payload FROM %s WHERE kind = 'log' ORDER BY id" % OUTPUT)
        return [(p["type"], p["message"]) for (p,) in self.cr.fetchall()]

    def restore(self):
        levels = script._read_backup(self.cr)
        script._restore_levels(self.env, self.cr, levels)
        script._restore_move_lines(self.cr)
        return levels

    def test_restores_what_the_pass_deleted(self):
        """The whole chain, in the order migrate() runs it."""
        levels = self.restore()

        with self.subTest("el respaldo marca como borrados los que el pase se llevó"):
            self.assertEqual(
                {level["id"]: level["deleted"] for level in levels},
                {1: True, 2: False, 3: True, 4: True},
            )

        with self.subTest("vuelven con su id original y sus valores de 19"):
            self.assertEqual(
                self.levels(),
                [
                    # Restored as it was: the rule of the PO turns it into an activity later.
                    (1, 1, -10, True, False, 7, None, None, "followup"),
                    # The survivor comes back from the pass with create_activity NULL,
                    # not false: nothing here touches it.
                    (2, 1, 11, True, None, 7, None, None, "followup"),
                    # The one that only scheduled an activity comes back with its summary and type.
                    (3, 1, 12, False, True, None, 4, "Llamar al cliente", "followup"),
                    # Its template is gone, so it comes back without one instead of failing.
                    (4, 2, 5, True, False, None, None, None, "followup"),
                ],
            )

        with self.subTest("restaurar no deja avisos"):
            self.assertEqual(self.logs(), [])

        with self.subTest("los apuntes recuperan su nivel, y el que el pase dejó no se pisa"):
            # 13 was on no level before the pass either: it is not in the backup and stays empty.
            self.assertEqual(self.items(), [(10, 1), (11, 2), (12, 4), (13, None)])

        with self.subTest("la secuencia queda arriba del id más alto"):
            self.cr.execute(
                "INSERT INTO account_followup_followup_line "
                "(company_id, delay, activity_default_responsible_type) "
                "VALUES (1, 99, 'followup') RETURNING id"
            )
            self.assertEqual(self.cr.fetchone()[0], 5)

        with self.subTest("una segunda corrida no duplica ni cambia nada"):
            before = self.levels()
            self.restore()
            self.assertEqual(self.levels(), before)

    def test_a_level_whose_days_are_taken_is_left_out(self):
        """The pass can leave a level on the days of a deleted one: days_uniq rejects both.

        Trying the insert anyway leaves an ERROR of the cursor in the log, and that alone
        turns the build of runbot red, so the level is left out before trying.
        """
        self.cr.execute(
            "INSERT INTO account_followup_followup_line "
            "(id, company_id, delay, activity_default_responsible_type) "
            "VALUES (9, 1, -10, 'followup')"
        )
        self.restore()

        with self.subTest("el que choca no vuelve, los otros sí"):
            self.assertEqual([level[0] for level in self.levels()], [2, 3, 4, 9])

        with self.subTest("el aviso dice qué nivel quedó afuera y por qué"):
            self.assertEqual(
                self.logs(),
                [
                    (
                        "warning",
                        "No se restauró el nivel de seguimiento 1 de la compañía 1: "
                        "otro nivel ya reclama los -10 días",
                    )
                ],
            )

        with self.subTest("el apunte que estaba en ese nivel queda sin nivel"):
            self.assertEqual(self.items(), [(10, None), (11, 2), (12, 4), (13, None)])

    def test_a_backup_without_the_activity_columns_still_restores(self):
        """A request sent before those columns were backed up has to finish anyway."""
        self.cr.execute(
            """
            ALTER TABLE account_followup_followup_line_bu
                DROP COLUMN activity_type_id, DROP COLUMN activity_summary,
                DROP COLUMN activity_note, DROP COLUMN activity_default_responsible_type
            """
        )
        levels = self.restore()
        self.assertEqual([level["activity_summary"] for level in levels], [None] * 4)
        # Restored without them, and with the default of the NOT NULL column.
        self.assertEqual(
            self.rows(
                "SELECT id, activity_summary, activity_default_responsible_type "
                "FROM account_followup_followup_line WHERE id = 3"
            ),
            [(3, None, "followup")],
        )

    def test_without_the_item_backup_it_says_so(self):
        """The levels come back, the items do not, and the customer note is told."""
        self.cr.execute("DROP TABLE account_move_line_followup_bu")
        self.restore()
        self.assertEqual(len(self.levels()), 4)
        self.assertEqual(self.items(), [(10, None), (11, 2), (12, None), (13, None)])
        self.assertEqual(
            self.logs(),
            [
                (
                    "warning",
                    "No existe account_move_line_followup_bu: "
                    "los apuntes no recuperaron su nivel de seguimiento",
                )
            ],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
