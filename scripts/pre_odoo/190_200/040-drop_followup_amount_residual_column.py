import logging

from oba import should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# Only on the jump to 20 (this folder is already that jump) and with the follow-up report.
TARGET_VERSION = 20
MODULES = ["account_reports"]


@timed
def migrate(cr, version):
    """Drop the ``amount_residual`` column of the follow-up report that has no xmlid.

    account_accountant_ux creates it in 19 from code, without an xmlid. Odoo 20 brings its own
    column with that label in the same report (``account_reports.followup_report_amount_residual``)
    and a new ``unique(report_id, expression_label)``. During the pass, Odoo matches the two and
    aborts with a NotNullViolation on ``account_report_column.name``, so this can not go after the
    pass. It stays in the old database for good; in 20 the module does not create the column, and
    Odoo's column takes its place.

    No table points to account_report_column, so the delete leaves nothing behind.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    cr.execute(
        """
        DELETE FROM account_report_column c
         USING ir_model_data r
         WHERE r.module = 'account_reports'
           AND r.name = 'followup_report'
           AND r.model = 'account.report'
           AND c.report_id = r.res_id
           AND c.expression_label = 'amount_residual'
           AND NOT EXISTS (
               SELECT 1
                 FROM ir_model_data d
                WHERE d.model = 'account.report.column'
                  AND d.res_id = c.id
           )
     RETURNING c.id
        """
    )
    dropped = [row_id for (row_id,) in cr.fetchall()]
    if dropped:
        _logger.info("Dropped follow-up report column(s) amount_residual without xmlid: ids %s", dropped)
