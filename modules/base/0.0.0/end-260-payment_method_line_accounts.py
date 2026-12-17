"""Set an account on the payment method lines of the bank and cash journals.

Takes over from the upgrade line 1321, which runs on the upgrades to 18 and 19. A line
without ``payment_account_id`` registers its payments without a journal entry, and the test
upgrade line 1352 warns about those journals after the upgrade (ticket 135674).

For each active bank or cash journal with a default account, the lines without an account get:
- the account the other lines of the journal already use: the one of the manual method if
  there is one, else the first one;
- if no line has one: a new "Outstanding <journal>" account on a bank journal, or the default
  account of the journal on a cash one.
The own checks and check printing lines without an account get a new
"Cheques diferidos a pagar <journal>" liability account instead.

The upgrade line also took the account out of its tax repartition lines while it wrote and
then set it as not reconcilable. That is not ported: 20 no longer makes an account
reconcilable when it becomes a payment account.

In ``modules/base/0.0.0`` so it runs on every jump, after the modules are loaded. A repeated
-u finds every line with an account and changes nothing.
"""

import logging

from odoo import Command
from odoo.upgrade import util
from oba import log_message, should_run, timed

_logger = logging.getLogger(__name__)

# Upgrades to 18 and 19 still run the upgrade line 1321.
FIRST_TARGET_VERSION = 20
CHECK_CODES = ("own_checks", "check_printing")


@timed
def migrate(cr, version):
    # Last in the series, as the upgrade line: the journals are the ones the client gets.
    if not should_run(cr, version, FIRST_TARGET_VERSION, modules=["account"], position="last"):
        return

    env = util.env(cr)
    journals = env["account.journal"].search(
        [
            ("type", "in", ("bank", "cash")),
            ("default_account_id", "!=", False),
            ("company_id.active", "=", True),
        ]
    )
    updated = 0
    for journal in journals:
        lines = (journal.inbound_payment_method_line_ids + journal.outbound_payment_method_line_ids).filtered(
            "payment_method_id"
        )
        check_lines = lines.filtered(lambda line: line.code in CHECK_CODES and not line.payment_account_id)
        other_lines = lines.filtered(lambda line: line.code not in CHECK_CODES)
        missing = other_lines.filtered(lambda line: not line.payment_account_id)
        if not missing and not check_lines:
            continue
        try:
            with cr.savepoint():
                if missing:
                    missing.payment_account_id = _payment_account(journal, other_lines - missing)
                if check_lines:
                    check_lines.payment_account_id = _create_account(
                        journal, "Cheques diferidos a pagar %s" % journal.name, "liability_current"
                    )
        except Exception as error:
            log_message(
                cr,
                "Could not set an account on the payment method lines of the journal %s (id %s): %s. "
                "Set one on each line of the journal before delivering the database."
                % (journal.name, journal.id, error),
                "warning",
                module="account",
            )
            continue
        updated += len(missing) + len(check_lines)
    _logger.info("Set an account on %s payment method lines", updated)


def _payment_account(journal, lines_with_account):
    if lines_with_account:
        manual = lines_with_account.filtered(lambda line: line.code == "manual")
        return (manual or lines_with_account)[0].payment_account_id
    if journal.type == "cash":
        return journal.default_account_id
    return _create_account(journal, "Outstanding %s" % journal.name, "asset_current")


def _create_account(journal, name, account_type):
    # The code depends on the company: read and search it in the one of the journal.
    company = journal.company_id
    Account = journal.env["account.account"].with_company(company)
    start_code = journal.default_account_id.with_company(company).code or (
        company.bank_account_code_prefix or ""
    ).ljust(6, "0")
    return Account.create(
        {
            "name": name,
            "code": Account._search_new_account_code(start_code),
            "account_type": account_type,
            "currency_id": journal.currency_id.id,
            "company_ids": [Command.set(company.ids)],
        }
    )
