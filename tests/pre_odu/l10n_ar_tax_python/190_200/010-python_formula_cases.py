import logging

_logger = logging.getLogger(__name__)

# Lineas de retencion con formula de Python que leen datos que cambian en 20. El post-migration
# de l10n_ar_tax_python 20.0.1.0.0 corrige lo que tiene equivalente exacto y deja el resto como
# esta, para la customer note. Los verifica modules/l10n_ar_tax_python/tests/expected_200.py.
#
# Una posicion fiscal por caso: 19 no deja dos lineas del mismo grupo de impuestos en una
# posicion. _load_records con noupdate es idempotente: re-correr no duplica registros.
CASES = [
    (
        "afp_python_formula_exact",
        "if partner.l10n_latam_identification_type_id.l10n_ar_afip_code == '80' and partner.l10n_ar_vat:\n"
        "    aliquot = default_tax.amount / 100\n"
        "if default_tax.l10n_ar_tax_type == 'earnings':\n"
        "    aliquot = 0.02\n"
        "if payment and payment.withholdings_amount > 0:\n"
        "    for line in payment.l10n_ar_withholding_line_ids:\n"
        "        if line.tax_id.l10n_ar_tax_type == 'iibb_total':\n"
        "            aliquot = 0.01\n",
    ),
    (
        "afp_python_formula_review",
        "if partner.l10n_latam_identification_type_id.name == 'DNI':\n"
        "    aliquot = 0.01\n"
        "if partner.property_account_position_id.l10n_ar_tax_type == 'withholding':\n"
        "    aliquot = 0.02\n"
        "if payment.amount > 1000:\n"
        "    aliquot = 0.03\n",
    ),
    # Preservacion: no lee nada que cambie en 20.
    ("afp_python_formula_clean", "if partner.empleador_padron:\n    aliquot = 0.01\n"),
]
MODULE = "upgrade_prepare_demo"


def migrate(env):
    model = "account.fiscal.position.l10n_ar_tax"
    if model not in env or "python_formula" not in env[model]._fields:
        return
    tax = env["account.tax"].search([("l10n_ar_withholding_payment_type", "=", "supplier")], limit=1)
    if not tax:
        _logger.warning("No supplier withholding tax to seed the python formulas: skipped")
        return
    for name, formula in CASES:
        env["account.fiscal.position"]._load_records(
            [
                {
                    "xml_id": "%s.%s_position" % (MODULE, name),
                    "values": {"name": "Formula de retencion %s" % name, "company_id": tax.company_id.id},
                    "noupdate": True,
                }
            ]
        )
        values = {
            "fiscal_position_id": env.ref("%s.%s_position" % (MODULE, name)).id,
            "default_tax_id": tax.id,
            "tax_type": "withholding",
            "webservice": "python_formula",
            "python_formula": formula,
        }
        env[model]._load_records([{"xml_id": "%s.%s" % (MODULE, name), "values": values, "noupdate": True}])
