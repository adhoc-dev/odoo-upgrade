# Declarative check of payment_pagos360/20.0.1.0.0/pre-migration.py.
#
# In 20 a payment method belongs to a single provider, unique by (provider_id, code).
# upgrade.odoo.com splits the pagos360 methods by provider without their xmlid; the script
# points each xmlid back to the method of the pagos360 provider before the module loads its
# data.
#
# There is no seed: the test base already has the module and its provider. The check runs
# after the -u; a green here also says the -u did not abort on the unique key.
#
# Only the state expected AFTER the -u is declared (ADR 0007).

EXPECTED = {
    "payment.method": {
        ref("payment_pagos360.payment_method_pagos360"): {
            "code": "pagos360",
            "provider_id": ref("payment_pagos360.payment_provider_pagos360"),
        },
        ref("payment_pagos360.payment_method_pagofacil"): {
            "code": "pagofacil",
            "provider_id": ref("payment_pagos360.payment_provider_pagos360"),
        },
        ref("payment_pagos360.payment_method_rapipago"): {
            "code": "rapipago",
            "provider_id": ref("payment_pagos360.payment_provider_pagos360"),
        },
    },
}
