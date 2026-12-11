# Test declarativo de l10n_ar_hr_payroll_base en el salto a 20, que saca los tipos de entrada
# del recibo (hr.payslip.input.type), los tipos de ausencia (hr.leave.type) y ssnid.
#
# pre-migration.py funde las reglas de cada concepto (una por estructura en 19) en rule_<c>,
# compartida por las tres estructuras. post-migration.py apunta las entradas a su regla y
# devuelve la configuracion de ausencias y el CUIL, con lo que respaldo
# scripts/pre_odoo/190_200/040-backup_l10n_ar_hr_payroll.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007). La base llega preparada por
# tests/pre_odu/l10n_ar_hr_payroll_base/190_200/010-payroll.py.

EXPECTED = {
    "hr.salary.rule": {
        # Una regla por concepto en las tres estructuras. Si falta una estructura, la fusion no
        # se hizo y los recibos de esa estructura quedan sin el concepto.
        ref("l10n_ar_hr_payroll_base.rule_basic"): {
            "code": "BASIC",
            "struct_ids": [
                ref("l10n_ar_hr_payroll_base.structure_monthly"),
                ref("l10n_ar_hr_payroll_base.structure_sac"),
                ref("l10n_ar_hr_payroll_base.structure_final"),
            ],
            # Sembrado solo en la regla de la estructura SAC: si viene vacio, la fusion lo perdio.
            "l10n_ar_lsd_code": "SAC_BASIC",
        },
    },
    "hr.work.entry.type": {
        # La configuracion del tipo de ausencia de 19 pasa al tipo de entrada de trabajo. Si
        # requires_allocation viene en False, no se restauro: la carga del modulo no corre en un -u.
        ref("l10n_ar_hr_payroll_base.work_entry_type_vacation"): {
            "requires_allocation": True,
            "leave_validation_type": "hr",
            "unit_of_measure": "day",
        },
    },
    "hr.employee": {
        # El CUIL que estaba en ssnid pasa a la identificacion. Si viene vacio, el libro de
        # sueldos frena por CUIL faltante.
        ref("upgrade_prepare_demo.payroll_employee_cuil_in_ssn"): {
            "identification_id": "20-30123456-3",
        },
    },
}
