"""Point the payslip inputs to their rule, and restore the time off settings and the CUIL.

Reads what scripts/pre_odoo/190_200/040-backup_l10n_ar_hr_payroll.py backed up on the old database:

- payslip inputs: in 20 an input points to its salary rule, not to an input type. Each input of an
  Argentinian payslip goes to the rule of its concept (rule_<code>, the one pre-migration.py left);
  an input the pass dropped comes back with its id.
- time off types: their settings live on the work entry type in 20. The module loads them once, at
  install, so on an update they come from the time off types of 19.
- CUIL: 20 drops the SSN number. When it held the CUIL and the identification number was empty, it
  goes to the identification number, which is where the module reads it.
"""

import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)

MODULE = "l10n_ar_hr_payroll_base"
INPUT_TABLE = "l10n_ar_hr_payroll_input_bu"
LEAVE_TYPE_TABLE = "l10n_ar_hr_payroll_leave_type_bu"
SSNID_TABLE = "l10n_ar_hr_payroll_ssnid_bu"
# Time off type of 19 -> work entry type of 20 that carries its settings.
LEAVE_TYPES = {
    "leave_type_vacation": "work_entry_type_vacation",
    "leave_type_unjustified": "work_entry_type_unjustified",
}


def _rule_by_code(cr):
    cr.execute(
        SQL(
            """
            SELECT r.code, r.id
              FROM ir_model_data d
              JOIN hr_salary_rule r ON r.id = d.res_id
             WHERE d.module = %s AND d.model = 'hr.salary.rule' AND d.name LIKE 'rule\\_%%'
            """,
            MODULE,
        )
    )
    return dict(cr.fetchall())


def _restore_inputs(cr):
    if not util.table_exists(cr, INPUT_TABLE):
        # Not "no inputs": nobody looked. Without the backup the inputs stay as the pass left them.
        _logger.warning("No %s: the payslip inputs were not checked. Did the pre-odoo run?", INPUT_TABLE)
        return
    rules = _rule_by_code(cr)
    if not rules:
        return
    mapping = SQL(", ").join(SQL("(%s, %s)", code, rule_id) for code, rule_id in rules.items())
    cr.execute(
        SQL(
            """
            UPDATE hr_payslip_input i
               SET salary_rule_id = m.rule_id
              FROM %(bu)s bu
              JOIN (VALUES %(mapping)s) AS m(code, rule_id) ON m.code = bu.code
             WHERE i.id = bu.id
               AND i.salary_rule_id IS DISTINCT FROM m.rule_id
            """,
            bu=SQL.identifier(INPUT_TABLE),
            mapping=mapping,
        )
    )
    _logger.info("Pointed %s payslip inputs to the rule of their concept", cr.rowcount)
    cr.execute(
        SQL(
            """
            INSERT INTO hr_payslip_input (id, payslip_id, salary_rule_id, name, amount, sequence,
                                          l10n_ar_quantity, l10n_ar_unit)
            SELECT bu.id, bu.payslip_id, m.rule_id, bu.name, bu.amount, COALESCE(bu.sequence, 10),
                   bu.l10n_ar_quantity, bu.l10n_ar_unit
              FROM %(bu)s bu
              JOIN (VALUES %(mapping)s) AS m(code, rule_id) ON m.code = bu.code
              JOIN hr_payslip p ON p.id = bu.payslip_id
                ON CONFLICT (id) DO NOTHING
            """,
            bu=SQL.identifier(INPUT_TABLE),
            mapping=mapping,
        )
    )
    if cr.rowcount:
        _logger.info("Restored %s payslip inputs that the pass dropped", cr.rowcount)
        cr.execute("SELECT setval('hr_payslip_input_id_seq', (SELECT max(id) FROM hr_payslip_input))")


def _restore_time_off_settings(cr):
    if not util.table_exists(cr, LEAVE_TYPE_TABLE):
        _logger.warning("No %s: the time off settings were not restored. Did the pre-odoo run?", LEAVE_TYPE_TABLE)
        return
    for leave_type, entry_type in LEAVE_TYPES.items():
        entry_type_id = util.ref(cr, f"{MODULE}.{entry_type}")
        if not entry_type_id:
            continue
        cr.execute(
            SQL(
                """
                UPDATE hr_work_entry_type w
                   SET requires_allocation = bu.requires_allocation,
                       leave_validation_type = bu.leave_validation_type,
                       allocation_validation_type = bu.allocation_validation_type,
                       employee_requests = bu.employee_requests,
                       request_unit = bu.request_unit,
                       unit_of_measure = CASE WHEN bu.request_unit = 'hour' THEN 'hour' ELSE 'day' END,
                       country_id = bu.country_id
                  FROM %(bu)s bu
                 WHERE w.id = %(entry_type)s
                   AND bu.xmlid = %(leave_type)s
                """,
                bu=SQL.identifier(LEAVE_TYPE_TABLE),
                entry_type=entry_type_id,
                leave_type=leave_type,
            )
        )
    _logger.info("Restored the time off settings of the vacation and unjustified absence types")


def _restore_cuil(cr):
    if not util.table_exists(cr, SSNID_TABLE):
        _logger.warning("No %s: the CUIL kept in the SSN number was not restored. Did the pre-odoo run?", SSNID_TABLE)
        return
    cr.execute(
        SQL(
            """
            UPDATE hr_version v
               SET identification_id = bu.ssnid
              FROM %(bu)s bu
             WHERE v.id = bu.id
               AND COALESCE(v.identification_id, '') = ''
            """,
            bu=SQL.identifier(SSNID_TABLE),
        )
    )
    _logger.info("Moved the CUIL of %s employee records from the SSN number to the identification number", cr.rowcount)


@timed
def migrate(cr, version):
    _restore_inputs(cr)
    _restore_time_off_settings(cr)
    _restore_cuil(cr)
