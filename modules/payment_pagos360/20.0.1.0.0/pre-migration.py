from odoo.upgrade import util
from oba import timed

METHOD_CODES = ["pagos360", "pagofacil", "rapipago"]


@timed
def migrate(cr, version):
    # In 20 a payment method belongs to a single provider. upgrade.odoo.com splits ours by
    # provider without their xmlid, and the module data would create them again over the
    # unique (provider_id, code): point each xmlid to the method of the pagos360 provider.
    provider_id = util.ref(cr, "payment_pagos360.payment_provider_pagos360")
    if not provider_id:
        return
    for code in METHOD_CODES:
        util.ensure_xmlid_match_record(
            cr,
            "payment_pagos360.payment_method_%s" % code,
            "payment.method",
            {"code": code, "provider_id": provider_id},
        )
