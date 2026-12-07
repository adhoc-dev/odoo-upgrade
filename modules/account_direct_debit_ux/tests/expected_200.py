"""Cuentas bancarias de los mandatos de débito directo después del salto a 20.

scripts/pre_upgrade/190_200/account_direct_debit_mandates.py deja de confianza (allow_out_payment)
las cuentas de las que cobran los mandatos: en 20 validar un mandato lo pide. Va en el pre_upgrade
y no en una migración de account_direct_debit_ux porque el módulo puede entrar como instalación
nueva, y ahí Odoo no corre sus migraciones.
"""

EXPECTED = {
    "res.partner.bank": {
        # Cuenta del mandato demo_mandate_cbu_galicia del demo de 19, que la crea sin confianza (el
        # create de account la fuerza a False). Si sigue en False, el pre_upgrade no corrió o no
        # encontró la cuenta, y el mandato no se puede validar en 20.
        ref("l10n_ar_account_direct_debit.res_partner_bank_cbu_galicia"): {
            "allow_out_payment": True,
        },
    },
}
