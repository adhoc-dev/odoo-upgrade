"""Move the journal book groups of ``account_journal_book_report`` to ledgers.

The module is retired in 20: the Argentinean daily book of ``l10n_ar_reports`` summarizes by
month the journals that have a ledger (``account.journal.journal_group_id``), where the module
used ``account.journal.book_group_id``. One ledger per book group name, set on the journals
that had that group.

Reads what scripts/pre_odoo/190_200/020-backup_journal_book_groups.py backed up on the old
database: after the pass the module is no longer installed, so neither it nor its tables
decide here.

A journal has only one ledger, and having one takes it out of the Local GAAP reports:
- a journal that already has a ledger keeps it, so a parallel accounting (IFRS, tax) is not
  broken; it loses its monthly summary in the daily book;
- ledger names are unique in 20: a book group named like an existing ledger gets a new ledger
  with a suffix, so its journals do not join the parallel accounting of the other one.
Both cases go to the request as a warning. A journal already on the ledger of its group, from
an earlier run, is left as it is.
"""

import logging

from odoo.tools import SQL
from odoo.upgrade import util
from oba import log_message, should_run, timed

_logger = logging.getLogger(__name__)

BACKUP_TABLE = "account_journal_book_group_bu"
# Same range as the pre_odoo script: the module is retired in 20.
FIRST_TARGET_VERSION = 20
LAST_TARGET_VERSION = 20
MODULE = "account_journal_book_report"
NAME_SUFFIX = " (Libro diario)"


@timed
def migrate(cr, version):
    # No modules: the gate would skip, as the module has no code in 20.
    if not should_run(cr, version, FIRST_TARGET_VERSION, LAST_TARGET_VERSION):
        return
    if not util.table_exists(cr, BACKUP_TABLE):
        # The normal case without the module in 19: the pre_odoo leaves no table.
        _logger.info("No %s: no journal book groups to move to ledgers", BACKUP_TABLE)
        return

    cr.execute(
        SQL(
            """
            SELECT bu.name, array_agg(j.id ORDER BY j.id)
              FROM %s bu
              JOIN account_journal j ON j.id = bu.id
             GROUP BY bu.name
             ORDER BY bu.name
            """,
            SQL.identifier(BACKUP_TABLE),
        )
    )
    groups = cr.fetchall()
    if not groups:
        _logger.info("No journal has a book group")
        return

    env = util.env(cr)
    Ledger = env["account.journal.group"].with_context(lang="en_US", active_test=False)
    Journal = env["account.journal"].with_context(lang="en_US", active_test=False)
    with_ledger, renamed = [], []
    for name, journal_ids in groups:
        journals = Journal.browse(journal_ids)
        # Moved by an earlier run: no warning on a repeated -u.
        journals = journals.filtered(lambda j, done=(name, name + NAME_SUFFIX): j.journal_group_id.name not in done)
        with_ledger += journals.filtered("journal_group_id").ids
        journals = journals.filtered(lambda j: not j.journal_group_id)
        if not journals:
            continue
        ledger_name = name
        if Ledger.search_count([("name", "=", name)]):
            ledger_name = name + NAME_SUFFIX
            renamed.append(name)
        ledger = Ledger.create({"name": ledger_name})
        journals.write({"journal_group_id": ledger.id})
        _logger.info("Ledger %r set on journals %s", ledger_name, journals.ids)

    if with_ledger:
        log_message(
            cr,
            "%s: these journals already had a ledger and kept it, without their book group: %s"
            % (MODULE, with_ledger),
            "warning",
            module="account_journal_book_report",
        )
    if renamed:
        log_message(
            cr,
            "%s: these book groups took a name already used by a ledger, created with %r: %s"
            % (MODULE, NAME_SUFFIX, renamed),
            "warning",
            module="account_journal_book_report",
        )
