import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Read by modules/base/0.0.0/end-270-restore_names.py, on the other side of the upgrade.
BACKUP_TABLES = {
    "account_account": "account_account_name_bu",
    "account_journal": "account_journal_name_bu",
    "account_payment_term": "account_payment_term_name_bu",
}
# The chart templates of 20 are the ones that overwrite the names.
FIRST_TARGET_VERSION = 20


@timed
def migrate(cr, version):
    """Back up the names of the accounts, journals and payment terms before the pass to Odoo.

    On the jump to 20 the chart template links existing records to its own xmlids and
    overwrites their name, and the translations are reloaded. The new database no longer
    has the names the client saw, so they are saved here, every language.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    for table, backup_table in BACKUP_TABLES.items():
        # Drops the backup table first, so one left by an earlier run does not reach a
        # request that skips.
        if not should_back_up(cr, backup_table, FIRST_TARGET_VERSION, modules=["account"]):
            continue
        _logger.info("Backing up the names of %s into %s", table, backup_table)
        create_backup(cr, backup_table, "SELECT id, name FROM %s WHERE name IS NOT NULL" % table)
