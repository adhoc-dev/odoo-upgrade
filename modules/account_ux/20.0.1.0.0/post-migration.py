import logging

from odoo.tools import SQL

from oba import timed

_logger = logging.getLogger(__name__)


def mark_other_expenses_not_monetary(cr):
    """Mark the "Other Expenses" accounts as not monetary.

    is_monetary is a stored compute, so adding expense_other to the non-monetary
    types in 20 does not fix the accounts that come from 19 with is_monetary set.
    """
    cr.execute(
        SQL(
            """
            UPDATE account_account
               SET is_monetary = FALSE
             WHERE account_type = %(account_type)s
               AND is_monetary
            """,
            account_type="expense_other",
        )
    )
    _logger.info("Marked %s other expenses accounts as not monetary", cr.rowcount)


def reset_payments_not_matched_with_the_bank(cr):
    """Send back to paid the payments that are reconciled without a bank match.

    In 19 a payment was paid when all its invoices were paid, even with its bank movement
    unmatched, and Odoo moves it to reconciled in 20. The state of account_ux in 20 follows only
    the bank match, and it is a stored compute that the upgrade does not recompute.
    """
    cr.execute(
        SQL(
            """
            UPDATE account_payment
               SET state = 'paid'
             WHERE state = 'reconciled'
               AND move_id IS NOT NULL
               AND is_matched IS NOT TRUE
            """
        )
    )
    _logger.info("Sent %s payments not matched with the bank back to paid", cr.rowcount)


@timed
def migrate(cr, version):
    _logger.info("Running account_ux post-migration for version %s", version)
    mark_other_expenses_not_monetary(cr)
    reset_payments_not_matched_with_the_bank(cr)
