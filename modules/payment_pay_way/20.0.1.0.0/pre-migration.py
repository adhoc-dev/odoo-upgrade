from odoo.upgrade import util
from oba import timed


@timed
def migrate(cr, version):
    # In 20 a payment method belongs to a single provider. upgrade.odoo.com splits ours by
    # provider without their xmlid, and the module data would create it again over the
    # unique (provider_id, code): point the xmlid to the method of the Payway provider.
    provider_id = util.ref(cr, "payment_pay_way.payment_provider_payway")
    if not provider_id:
        return
    util.ensure_xmlid_match_record(
        cr,
        "payment_pay_way.payment_method_pay_way",
        "payment.method",
        {"code": "payway", "provider_id": provider_id},
    )
