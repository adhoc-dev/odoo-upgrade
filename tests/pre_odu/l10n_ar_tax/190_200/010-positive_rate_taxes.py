import logging

_logger = logging.getLogger(__name__)

# Impuestos con alicuota como los crea _ensure_tax de l10n_ar_tax 19 (padron o formula): una copia
# del impuesto del grupo con amount = la alicuota, en positivo. En 20 _ensure_tax busca las
# retenciones con -abs(rate): si la retencion llega positiva, no la encuentra, intenta crear otra
# con el mismo nombre y el pago falla. Los verifica modules/l10n_ar_tax/tests/expected_200.py.
#
# Las retenciones del plan de cuentas tienen amount 0 en 19 y en 20, asi que solo las copias
# llevan un signo que importe. El copy no pasa por _load_records: el xmlid se crea a mano y,
# si ya existe, el caso no se vuelve a sembrar.
MODULE = "upgrade_prepare_demo"
RATE = 2.5


def _seed(env, name, template):
    if env.ref("%s.%s" % (MODULE, name), raise_if_not_found=False):
        return
    tax = template.copy(
        default={"amount": RATE, "active": True, "name": "%s %s%% upgrade" % (template.name, RATE)}
    )
    env["ir.model.data"].create(
        {"module": MODULE, "name": name, "model": "account.tax", "res_id": tax.id, "noupdate": True}
    )


def migrate(env):
    Tax = env["account.tax"].with_context(active_test=False)
    if "l10n_ar_withholding_payment_type" not in Tax._fields or "l10n_ar_state_id" not in Tax._fields:
        return
    withholding = Tax.search(
        [("country_code", "=", "AR"), ("l10n_ar_withholding_payment_type", "=", "supplier")], limit=1
    )
    if withholding:
        # Retencion a proveedor creada por el padron o la formula: positiva en 19.
        _seed(env, "tax_supplier_withholding_positive", withholding)
    else:
        _logger.warning("No AR supplier withholding tax to copy: the positive withholding was not seeded")
    perception = Tax.search(
        [
            ("country_code", "=", "AR"),
            ("type_tax_use", "=", "sale"),
            ("amount_type", "=", "percent"),
            ("l10n_ar_withholding_payment_type", "=", False),
            ("l10n_ar_state_id", "!=", False),
        ],
        limit=1,
    )
    if perception:
        # Percepcion creada por el padron: positiva en 19 y en 20, no tiene que cambiar.
        _seed(env, "tax_perception_positive", perception)
    else:
        _logger.warning("No AR perception tax to copy: the positive perception was not seeded")
