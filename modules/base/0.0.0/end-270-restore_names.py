"""Give accounts, journals and payment terms the names they had before the pass to Odoo.

The chart template of 20 links existing records to its own xmlids and overwrites their name,
and the translations are reloaded with the standard ones. For example the bank account of a
client with the code 1.1.1.02.004 shows as "Outstanding Payments", and a journal changes the
case of a letter.

scripts/pre_odoo/always/270-backup_names.py saved the name, every language, on the old
database. Here the whole name goes back to the saved value. Merging language by language is
not enough: the new database has the template translation in es_419, and a language the old
name did not have would keep it and show the standard name.

The xmlids, the codes and everything else are not touched. Idempotent: a second run finds
the names already restored. Records created by the jump have no backup and are not touched.

In ``modules/base/0.0.0`` so it runs on every jump, after the modules are loaded.
"""

import logging

from odoo.tools import SQL
from odoo.upgrade import util
from oba import should_run, timed

_logger = logging.getLogger(__name__)

# Read from scripts/pre_odoo/always/270-backup_names.py, on the other side of the upgrade.
BACKUP_TABLES = {
    "account_account": "account_account_name_bu",
    "account_journal": "account_journal_name_bu",
    "account_payment_term": "account_payment_term_name_bu",
}
FIRST_TARGET_VERSION = 20


@timed
def migrate(cr, version):
    if not should_run(cr, version, FIRST_TARGET_VERSION, modules=["account"], position="last"):
        return

    for table, backup_table in BACKUP_TABLES.items():
        if not util.table_exists(cr, backup_table):
            _logger.info("No %s: no names of %s to restore", backup_table, table)
            continue
        cr.execute(
            SQL(
                """
                UPDATE %(table)s t
                   SET name = bu.name
                  FROM %(backup)s bu
                 WHERE bu.id = t.id
                   AND t.name IS DISTINCT FROM bu.name
                """,
                table=SQL.identifier(table),
                backup=SQL.identifier(backup_table),
            )
        )
        _logger.info("Restored the name of %s records of %s", cr.rowcount, table)
