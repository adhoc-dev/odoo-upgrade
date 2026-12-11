import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Odoo 20 removes hr.payslip.input.type and hr.leave.type, and the CUIL field ssnid of
# hr.version. l10n_ar_hr_payroll_base moves to one salary rule per concept fed by its payslip
# input, and to the time off settings on the work entry type. What the pass can drop or map in
# its own way is backed up here and read on the other side by:
#   modules/l10n_ar_hr_payroll_base/20.0.1.0.0/post-migration.py: the payslip inputs, the time off
#   settings and the CUIL.
MODULE = "l10n_ar_hr_payroll_base"
INPUT_TABLE = "l10n_ar_hr_payroll_input_bu"
LEAVE_TYPE_TABLE = "l10n_ar_hr_payroll_leave_type_bu"
SSNID_TABLE = "l10n_ar_hr_payroll_ssnid_bu"


@timed
def migrate(cr, version):
    """Back up the payslip inputs, time off types and CUIL of l10n_ar_hr_payroll_base.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if should_back_up(cr, INPUT_TABLE, first_target=20, last_target=20, modules=[MODULE]):
        _logger.info("Backing up the payslip inputs of the Argentinian structures into %s", INPUT_TABLE)
        create_backup(
            cr,
            INPUT_TABLE,
            """
            SELECT i.id, i.payslip_id, t.code, i.name, i.amount, i.sequence, i.l10n_ar_quantity, i.l10n_ar_unit
              FROM hr_payslip_input i
              JOIN hr_payslip_input_type t ON t.id = i.input_type_id
              JOIN hr_payslip p ON p.id = i.payslip_id
              JOIN hr_payroll_structure s ON s.id = p.struct_id
             WHERE s.l10n_ar_kind IS NOT NULL
            """,
        )

    if should_back_up(cr, LEAVE_TYPE_TABLE, first_target=20, last_target=20, modules=[MODULE]):
        _logger.info("Backing up the time off types of %s into %s", MODULE, LEAVE_TYPE_TABLE)
        create_backup(
            cr,
            LEAVE_TYPE_TABLE,
            """
            SELECT t.id, d.name AS xmlid, t.work_entry_type_id, t.requires_allocation, t.leave_validation_type,
                   t.allocation_validation_type, t.employee_requests, t.request_unit, t.country_id
              FROM hr_leave_type t
              JOIN ir_model_data d ON d.model = 'hr.leave.type' AND d.res_id = t.id
             WHERE d.module = %s
            """,
            [MODULE],
        )

    if should_back_up(cr, SSNID_TABLE, first_target=20, last_target=20, modules=[MODULE]):
        # Only Argentinian companies: elsewhere the field is a social security number, not the CUIL.
        _logger.info("Backing up the CUIL kept in the SSN number into %s", SSNID_TABLE)
        create_backup(
            cr,
            SSNID_TABLE,
            """
            SELECT v.id, v.ssnid
              FROM hr_version v
              JOIN res_company c ON c.id = v.company_id
              JOIN res_partner p ON p.id = c.partner_id
              JOIN res_country co ON co.id = p.country_id
             WHERE co.code = 'AR'
               AND COALESCE(v.ssnid, '') != ''
               AND COALESCE(v.identification_id, '') = ''
            """,
        )
