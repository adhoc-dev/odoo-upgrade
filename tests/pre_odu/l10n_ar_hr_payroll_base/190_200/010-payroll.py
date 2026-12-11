import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# Casos de l10n_ar_hr_payroll_base en el salto a 20, que saca los tipos de entrada y de ausencia
# y el campo ssnid. Los migran modules/l10n_ar_hr_payroll_base/20.0.1.0.0/pre-migration.py y
# post-migration.py, con lo que respalda scripts/pre_odoo/190_200/040-backup_l10n_ar_hr_payroll.py.
# Los verifica modules/l10n_ar_hr_payroll_base/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: el modulo es nuevo en 19 y puede no estar en la base canonica. Ademas
# la data del modulo no trae un codigo LSD solo en la regla de una estructura ni un empleado con
# el CUIL en el campo SSN.
#
#   regla BASIC con codigo LSD solo en la estructura SAC -> la regla fusionada lo conserva
#   empleado con el CUIL en ssnid y sin identificacion   -> el CUIL pasa a la identificacion
MODULE = "l10n_ar_hr_payroll_base"
EMPLOYEE_XMLID = "upgrade_prepare_demo.payroll_employee_cuil_in_ssn"
CUIL = "20-30123456-3"


def migrate(env):
    module = env["ir.module.module"].search([("name", "=", MODULE)])
    if not module:
        _logger.info("%s no esta en esta base - no se siembra nada", MODULE)
        return
    if module.state != "installed":
        module.button_immediate_install()
        # The install builds a new registry: the old environment does not know the module.
        env = api.Environment(env.cr, SUPERUSER_ID, {})
    company = env["res.company"].search([("partner_id.country_id.code", "=", "AR")], order="id", limit=1)
    if not company:
        _logger.info("No hay compania argentina - no se siembra el empleado")
    elif not env.ref(EMPLOYEE_XMLID, raise_if_not_found=False):
        env["hr.employee"]._load_records(
            [
                {
                    "xml_id": EMPLOYEE_XMLID,
                    "values": {
                        "name": "Empleado con el CUIL en el SSN",
                        "company_id": company.id,
                        "ssnid": CUIL,
                        "identification_id": False,
                    },
                    "noupdate": True,
                }
            ]
        )
    env.ref("%s.rule_monthly_basic" % MODULE).l10n_ar_lsd_code = False
    env.ref("%s.rule_sac_basic" % MODULE).l10n_ar_lsd_code = "SAC_BASIC"
