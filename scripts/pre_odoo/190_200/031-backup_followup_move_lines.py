import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Read by modules/base/0.0.0/end-230-followup_levels.py, on the other side of the upgrade.
BACKUP_TABLE = "account_move_line_followup_bu"
FIRST_TARGET_VERSION = 20
LAST_TARGET_VERSION = 20


@timed
def migrate(cr, version):
    """Back up the follow-up level of each journal item, before the database is sent to Odoo.

    The pass deletes the levels that were not automatic and leaves the items that were on one
    with followup_line_id NULL: the item stays, what it loses is where it was in the dunning.
    Nothing else says it, so the consumer restores the link from here after putting the levels
    back, and without it an invoice of a restored level never gets last_auto_reminder.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_back_up(cr, BACKUP_TABLE, FIRST_TARGET_VERSION, LAST_TARGET_VERSION, modules=["account_followup"]):
        return

    _logger.info("Backing up the follow-up level of the journal items into %s", BACKUP_TABLE)
    count = create_backup(
        cr,
        BACKUP_TABLE,
        """
        SELECT id, followup_line_id
          FROM account_move_line
         WHERE followup_line_id IS NOT NULL
        """,
    )
    _logger.info("Backed up %s journal items with a follow-up level", count)
