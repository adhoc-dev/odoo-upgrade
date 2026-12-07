import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Read by modules/base/0.0.0/end-220-journal_book_groups_to_ledgers.py, on the other side of the upgrade.
BACKUP_TABLE = "account_journal_book_group_bu"
MODULE = "account_journal_book_report"
# The module is retired in 20.
FIRST_TARGET_VERSION = 20
LAST_TARGET_VERSION = 20


@timed
def migrate(cr, version):
    """Back up the journal book group of each journal before the database is sent to Odoo.

    account_journal_book_report has no code in 20. After the pass it is no longer installed,
    so the consumer cannot rely on the module or its tables: it reads the journals and the
    name of their book group from here.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    # Drops BACKUP_TABLE first, so a table left by an earlier run does not reach a request
    # that skips.
    if not should_back_up(cr, BACKUP_TABLE, FIRST_TARGET_VERSION, LAST_TARGET_VERSION, modules=[MODULE]):
        return

    _logger.info("Backing up the journal book groups into %s", BACKUP_TABLE)
    count = create_backup(
        cr,
        BACKUP_TABLE,
        """
        SELECT j.id, g.name
          FROM account_journal j
          JOIN account_journal_book_group g ON g.id = j.book_group_id
        """,
    )
    _logger.info("%s journals with a book group backed up", count)
