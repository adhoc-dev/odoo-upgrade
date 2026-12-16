"""The channel between a migration script and the upgrade request: what comes in
(``request_context``) and what goes out (``log_message``, ``set_result``, ``set_breaks``,
``create_record_provider``, ``notify_provider``).

The tests play the runner: they write the parameter and create the output table the way
``odoo_obaupgrade.py`` does, and check that what the helpers leave is what it reads back.
They create and drop their own Postgres database; Odoo does not need to be running, only
importable.

    /home/odoo/venv/bin/python lib/oba/tests/test_request_channel.py

``ODOO_PATH`` and ``UPGRADE_TEST_DB`` point them at another checkout or another database.
"""

import json
import os
import subprocess
import sys
import unittest

ODOO_PATH = os.environ.get("ODOO_PATH", "/home/odoo/src/odoo")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEST_DB = os.environ.get("UPGRADE_TEST_DB", "upgrade_request_channel_test")

try:
    import odoo.upgrade  # noqa: E402
except ImportError:
    sys.path.insert(0, ODOO_PATH)

    import odoo.upgrade  # noqa: E402

sys.path.insert(0, os.path.join(REPO, "lib"))

import psycopg2  # noqa: E402

from oba import (  # noqa: E402
    UPGRADE_TICKET,
    create_record_provider,
    log_message,
    notify_provider,
    request_context,
    set_breaks,
    set_result,
)
from oba.output import TABLE  # noqa: E402
from oba.request_context import PARAMETER  # noqa: E402


class RequestChannelCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["dropdb", "--if-exists", TEST_DB], check=True)
        # UTF8 from template0: a template1 in SQL_ASCII cannot take the messages' accents
        subprocess.run(["createdb", "-E", "UTF8", "-T", "template0", TEST_DB], check=True)
        cls.conn = psycopg2.connect(dbname=TEST_DB)
        cls.conn.autocommit = True

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        subprocess.run(["dropdb", "--if-exists", TEST_DB], check=True)

    def setUp(self):
        self.cr = self.conn.cursor()
        self.cr.execute("DROP TABLE IF EXISTS ir_config_parameter, %s" % TABLE)
        self.cr.execute("CREATE TABLE ir_config_parameter (key varchar PRIMARY KEY, value text)")
        # As the runner creates it before the -u
        self.cr.execute(
            """
            CREATE TABLE {table} (
                id serial PRIMARY KEY,
                kind varchar NOT NULL,
                payload jsonb NOT NULL,
                create_date timestamp DEFAULT (now() at time zone 'UTC')
            )
            """.format(table=TABLE)
        )

    def rows(self):
        self.cr.execute("SELECT kind, payload FROM %s ORDER BY id" % TABLE)
        return self.cr.fetchall()


class TestRequestContext(RequestChannelCase):
    def write(self, value):
        self.cr.execute("INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s)", (PARAMETER, value))

    def test_empty_without_the_parameter(self):
        """A runbot or local -u has no request: the script sees an empty context."""
        self.assertEqual(request_context(self.cr), {})

    def test_reads_what_the_runner_wrote(self):
        context = {"from_version": "18.0", "is_last_in_series": True, "parameters": {"a": 1}}
        self.write(json.dumps(context))
        self.assertEqual(request_context(self.cr), context)

    def test_garbage_is_an_empty_context(self):
        """A value that is not the runner's dict cannot make a script fail: it falls back."""
        self.write("not json")
        self.assertEqual(request_context(self.cr), {})
        self.cr.execute("UPDATE ir_config_parameter SET value = %s", ('["a", "list"]',))
        self.assertEqual(request_context(self.cr), {})


class TestOutput(RequestChannelCase):
    def test_log_message_leaves_the_row_the_runner_reads(self):
        log_message(self.cr, "Módulos desinstalados: ['a']", "warning")
        ((kind, payload),) = self.rows()
        self.assertEqual(kind, "log")
        self.assertEqual(payload["message"], "Módulos desinstalados: ['a']")
        self.assertEqual(payload["type"], "warning")
        # The caller, relative to the repo: here the test itself
        self.assertEqual(payload["migration_script"], "lib/oba/tests/test_request_channel.py")

    def test_info_leaves_no_row_and_goes_to_the_log(self):
        with self.assertLogs("oba.output", "INFO") as logs:
            log_message(self.cr, "todo bien")
        self.assertEqual(self.rows(), [])
        self.assertIn("todo bien", logs.output[0])

    def test_module_travels_in_the_payload(self):
        log_message(self.cr, "x", "warning", module="account")
        self.assertEqual(self.rows()[0][1]["module"], "account")

    def test_without_module_the_key_is_absent(self):
        log_message(self.cr, "x", "error")
        self.assertNotIn("module", self.rows()[0][1])

    def test_the_type_is_one_the_provider_knows(self):
        with self.assertRaises(ValueError):
            log_message(self.cr, "x", "debug")
        self.assertEqual(self.rows(), [])

    def test_result_and_breaks_have_their_own_kind(self):
        set_result(self.cr, "3 módulos desinstalados")
        set_breaks(self.cr, "sin catálogo")
        self.assertEqual(
            [(kind, payload["message"]) for kind, payload in self.rows()],
            [("result", "3 módulos desinstalados"), ("breaks", "sin catálogo")],
        )
        self.assertEqual(self.rows()[1][1]["migration_script"], "lib/oba/tests/test_request_channel.py")

    def test_without_the_table_nothing_is_written_and_nothing_fails(self):
        """No runner, no table: a script that logs must not break a local -u."""
        self.cr.execute("DROP TABLE %s" % TABLE)
        log_message(self.cr, "nadie escucha")
        set_result(self.cr, "nadie escucha")
        self.cr.execute("SELECT 1 FROM information_schema.tables WHERE table_name = %s", (TABLE,))
        self.assertIsNone(self.cr.fetchone(), "the helper does not create the table: that is the runner's job")

    def test_create_record_provider_leaves_the_row_the_provider_creates_from(self):
        handle = create_record_provider(
            self.cr, "helpdesk.ticket", {"name": "x", "parent_id": 7}, context={"mail_notrack": True}, ref="r1"
        )
        ((kind, payload),) = self.rows()
        self.assertEqual(kind, "provider_record")
        self.assertEqual(
            payload,
            {
                "ref": "r1",
                "model": "helpdesk.ticket",
                "vals": {"name": "x", "parent_id": 7},
                "context": {"mail_notrack": True},
                "migration_script": "lib/oba/tests/test_request_channel.py",
            },
        )
        self.assertEqual(handle, {"ref": "r1", "model": "helpdesk.ticket", "id": None, "deferred": True})

    def test_a_request_marker_travels_as_the_provider_reads_it(self):
        create_record_provider(self.cr, "helpdesk.ticket", {"name": "x", "parent_id": UPGRADE_TICKET})
        self.assertEqual(self.rows()[0][1]["vals"]["parent_id"], {"$request": "upgrade_ticket"})

    def test_create_record_provider_without_ref_or_context(self):
        handle = create_record_provider(self.cr, "helpdesk.ticket", {"name": "x"})
        ((_kind, payload),) = self.rows()
        self.assertTrue(payload["ref"], "without a ref a retried callback would duplicate the record")
        self.assertEqual(payload["ref"], handle["ref"])
        self.assertEqual(payload["context"], {})

    def test_create_record_provider_without_the_table_only_logs(self):
        self.cr.execute("DROP TABLE %s" % TABLE)
        with self.assertLogs("oba.output", "INFO") as logs:
            handle = create_record_provider(self.cr, "helpdesk.ticket", {"name": "nadie escucha"})
        self.assertIn("provider_record", logs.output[0])
        self.assertIn("nadie escucha", logs.output[0])
        self.assertTrue(handle["deferred"])

    def test_notify_provider_leaves_the_row_the_provider_dispatches(self):
        notify_provider(self.cr, "missing_personalizations", {"modules": ["a", "b"]})
        notify_provider(self.cr, "nothing_missing")
        self.assertEqual(
            self.rows(),
            [
                (
                    "notice",
                    {
                        "type": "missing_personalizations",
                        "data": {"modules": ["a", "b"]},
                        "migration_script": "lib/oba/tests/test_request_channel.py",
                    },
                ),
                (
                    "notice",
                    {
                        "type": "nothing_missing",
                        "data": {},
                        "migration_script": "lib/oba/tests/test_request_channel.py",
                    },
                ),
            ],
        )

    def test_a_malformed_notice_fails_before_writing(self):
        cases = [
            ("", {}),
            (None, {}),
            (["a"], {}),
            ("a", ["modules"]),
            ("a", {1: "x"}),
            ("a", {"x": object()}),
        ]
        for type_, data in cases:
            with self.subTest(type=type_, data=data), self.assertRaises(ValueError):
                notify_provider(self.cr, type_, data)
        self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main()
