import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)

# The other half: scripts/pre_odoo/190_200/070-module_renames.py renames account_direct_debit
# before the dump, and module_changes.json gives it the name account_direct_debit_ux. Here our
# mandates become Odoo's.
TABLE = "account_direct_debit_mandate"


@timed
def migrate(cr, version):
    if not util.module_installed(cr, "account_direct_debit_ux"):
        return

    _logger.info("Moving direct debit mandates to Odoo's account.direct.debit.mandate")
    # Same table name for both models, so only the references change
    util.rename_model(cr, "account.direct_debit.mandate", "account.direct.debit.mandate")
    util.rename_field(cr, "account.payment", "direct_debit_mandate_id", "mandate_id")
    # Each format becomes the mandate type with the same key: the journal keeps its value
    util.rename_field(cr, "account.journal", "direct_debit_format", "direct_debit_mandate_type")

    # Odoo's mandate requires these. Filled before its install, or every mandate would get
    # the same default identifier and break its unique constraint.
    util.create_column(cr, TABLE, "name", "varchar")
    util.create_column(cr, TABLE, "start_date", "date")
    util.create_column(cr, TABLE, "mandate_type", "varchar")
    cr.execute(
        SQL(
            """
            UPDATE %(table)s
               SET name = COALESCE(name, 'DD-' || id),
                   start_date = COALESCE(start_date, create_date::date)
             WHERE name IS NULL OR start_date IS NULL
            """,
            table=SQL.identifier(TABLE),
        )
    )
    _fill_mandate_type(cr)
    _fill_company(cr)
    _trust_mandate_bank_accounts(cr)
    # Shows dd_count, a field 20 drops: until the end of the -u it breaks the partner views that inherit it
    util.remove_view(cr, "account_direct_debit_ux.account_sdd_res_partner_view")

    util.force_install_module(cr, "account_direct_debit")


def _fill_mandate_type(cr):
    cr.execute(
        SQL(
            """
            UPDATE %(table)s m
               SET mandate_type = j.direct_debit_mandate_type
              FROM account_journal j
             WHERE j.id = m.journal_id
               AND m.mandate_type IS NULL
            """,
            table=SQL.identifier(TABLE),
        )
    )
    # A journal without format (e.g. Santander in gestionar) needs its p13n to declare a mandate type
    cr.execute(
        SQL(
            """
            SELECT journal_id, count(*), array_agg(id ORDER BY id)
              FROM %(table)s
             WHERE mandate_type IS NULL
          GROUP BY journal_id
            """,
            table=SQL.identifier(TABLE),
        )
    )
    for journal_id, count, mandate_ids in cr.fetchall():
        _logger.warning(
            "%s direct debit mandates of journal %s without mandate type, Odoo requires one: %s",
            count,
            journal_id,
            mandate_ids,
        )


def _fill_company(cr):
    cr.execute(
        SQL(
            """
            UPDATE %(table)s m
               SET company_id = j.company_id
              FROM account_journal j
             WHERE j.id = m.journal_id
               AND m.company_id IS NULL
            """,
            table=SQL.identifier(TABLE),
        )
    )
    cr.execute(SQL("SELECT id FROM res_company"))
    companies = cr.fetchall()
    if len(companies) == 1:
        cr.execute(
            SQL(
                "UPDATE %(table)s SET company_id = %(company)s WHERE company_id IS NULL",
                table=SQL.identifier(TABLE),
                company=companies[0][0],
            )
        )
    cr.execute(SQL("SELECT array_agg(id) FROM %(table)s WHERE company_id IS NULL", table=SQL.identifier(TABLE)))
    if missing := cr.fetchone()[0]:
        _logger.warning("Direct debit mandates without company, Odoo requires one: %s", missing)


def _trust_mandate_bank_accounts(cr):
    """In 20 validating a mandate asks for a trusted account.

    Only the mandate accounts: trusting every account would also lift Odoo's check on paying vendors.
    """
    # Added by l10n_ar_account_direct_debit in 19
    if not util.column_exists(cr, TABLE, "partner_bank_id"):
        return
    cr.execute(
        SQL(
            """
            UPDATE res_partner_bank
               SET allow_out_payment = TRUE
             WHERE NOT COALESCE(allow_out_payment, FALSE)
               AND id IN (SELECT partner_bank_id FROM %(table)s WHERE partner_bank_id IS NOT NULL)
            """,
            table=SQL.identifier(TABLE),
        )
    )
    _logger.info("Trusted %s bank accounts of direct debit mandates", cr.rowcount)
