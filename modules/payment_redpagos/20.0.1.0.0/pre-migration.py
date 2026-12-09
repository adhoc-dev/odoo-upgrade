from odoo.upgrade import util
from oba import timed


@timed
def migrate(cr, version):
    # In 20 a payment method belongs to a single provider. upgrade.odoo.com splits ours by
    # provider without their xmlid, and the module data would create it again over the
    # unique (provider_id, code): point the xmlid to the method of the Red Pagos provider.
    provider_id = util.ref(cr, "payment_redpagos.payment_provider_redpagos")
    if not provider_id:
        return
    util.ensure_xmlid_match_record(
        cr,
        "payment_redpagos.payment_method_redpagos",
        "payment.method",
        {"code": "redpagos", "provider_id": provider_id},
    )
