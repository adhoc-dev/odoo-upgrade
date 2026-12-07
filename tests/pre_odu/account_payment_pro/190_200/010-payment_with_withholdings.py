import logging

_logger = logging.getLogger(__name__)

# Caso de account_payment_pro/20.0.1.0.0/end-migration.py, que fija el modo de retencion
# (`withhold`) de los pagos migrados. Lo verifica account_payment_pro/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: la base canonica ya trae pagos con retenciones de l10n_ar_tax, pero
# los crea la demo por Python, sin xmlid. No se crea ni se cambia nada: se le pone un xmlid a
# uno de esos pagos.
#
#   pago publicado, en la moneda de la compania, con retenciones y neto mayor a cero
#       -> withhold = withhold_pay
#
# La moneda de la compania y el metodo que no es un bundle evitan los pagos que el post de
# l10n_ar_tax deja afuera o no pasa a bruto.
XMLID = "payment_with_withholdings"


def migrate(env):
    if env["ir.model.data"].search_count([("module", "=", "upgrade_prepare_demo"), ("name", "=", XMLID)]):
        return
    if "l10n_ar.payment.withholding" not in env:
        _logger.info("l10n_ar_tax is not installed - not seeding a payment with withholdings")
        return
    payments = env["account.payment"].search(
        [
            ("id", "in", env["l10n_ar.payment.withholding"].search([]).payment_id.ids),
            ("state", "in", ["in_process", "paid"]),
            ("amount", ">=", 1),
        ],
        order="id",
    )
    payment = payments.filtered(
        lambda p: p.currency_id == p.company_id.currency_id
        and p.payment_method_line_id.payment_method_id.code != "payment_bundle"
    )[:1]
    if not payment:
        # Sin pago no hay caso: lo dice el check como ref ausente
        _logger.info("No posted payment with withholdings in this database - not seeding it")
        return
    env["ir.model.data"].create(
        {
            "module": "upgrade_prepare_demo",
            "name": XMLID,
            "model": "account.payment",
            "res_id": payment.id,
            "noupdate": True,
        }
    )
    _logger.info("Seeded %s on account.payment %s", XMLID, payment.id)
