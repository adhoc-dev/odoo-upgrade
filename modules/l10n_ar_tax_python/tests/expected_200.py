# l10n_ar_tax_python 19 -> 20 (tarea 81661).
#
# El post-migration de 20.0.1.0.0 corrige en python_formula lo que tiene equivalente exacto en 20:
#   .l10n_latam_identification_type_id.l10n_ar_afip_code -> .l10n_ar_afip_code
#   <x>.l10n_ar_vat -> el CUIT sin guiones de <x>.vat cuando <x>.l10n_ar_afip_code == '80'
#   default_tax / tax_id .l10n_ar_tax_type -> .l10n_ar_withholding_tax_type
#   default_tax.amount -> abs(default_tax.amount)
#   .l10n_ar_withholding_line_ids -> .withholding_line_ids
#   .withholdings_amount -> .destination_currency_withholding_amount
# Lo demas no lo toca: lo deja para la customer note (UL 2806).
# La siembra esta en tests/pre_odu/l10n_ar_tax_python/190_200/.
EXPECTED = {
    "account.fiscal.position.l10n_ar_tax": {
        # Rama "todo tiene equivalente": parte de una formula con los seis datos que cambian en 20.
        # Si queda algun nombre viejo, el pago a proveedor da error al calcular la retencion; si el
        # l10n_ar_tax_type de la posicion fiscal tambien se renombra, la formula rompe igual.
        ref("upgrade_prepare_demo.afp_python_formula_exact"): {
            "python_formula": (
                "if partner.l10n_ar_afip_code == '80' and (partner.l10n_ar_afip_code == '80' and "
                "(partner.vat or '').replace('-', '').replace(' ', '').replace('/', '') or False):\n"
                "    aliquot = abs(default_tax.amount) / 100\n"
                "if default_tax.l10n_ar_withholding_tax_type == 'earnings':\n"
                "    aliquot = 0.02\n"
                "if payment and payment.destination_currency_withholding_amount > 0:\n"
                "    for line in payment.withholding_line_ids:\n"
                "        if line.tax_id.l10n_ar_withholding_tax_type == 'iibb_total':\n"
                "            aliquot = 0.01\n"
            ),
        },
        # Rama "sin equivalente exacto": parte de una formula que lee el tipo de identificacion por
        # nombre, el l10n_ar_tax_type de la posicion fiscal (que sigue en 20) y payment sin
        # contemplar que llegue vacio. Tiene que quedar igual: si cambia, el script adivino un
        # reemplazo que no es exacto en vez de dejarselo al cliente.
        ref("upgrade_prepare_demo.afp_python_formula_review"): {
            "python_formula": (
                "if partner.l10n_latam_identification_type_id.name == 'DNI':\n"
                "    aliquot = 0.01\n"
                "if partner.property_account_position_id.l10n_ar_tax_type == 'withholding':\n"
                "    aliquot = 0.02\n"
                "if payment.amount > 1000:\n"
                "    aliquot = 0.03\n"
            ),
        },
        # Preservacion: la formula no lee nada que cambie en 20 y tiene que quedar igual.
        ref("upgrade_prepare_demo.afp_python_formula_clean"): {
            "python_formula": "if partner.empleador_padron:\n    aliquot = 0.01\n",
        },
    },
}
