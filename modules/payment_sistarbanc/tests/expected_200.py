# Declarative check of payment_sistarbanc/20.0.1.0.0/pre-migration.py.
#
# In 20 a payment method belongs to a single provider, unique by (provider_id, code).
# upgrade.odoo.com splits the Sistarbanc method by provider without its xmlid; the script
# points the xmlid back to the method of the Sistarbanc provider before the module loads its
# data. A green here also says the -u did not abort on the unique key.
#
# Seed: tests/pre_odu/payment_sistarbanc/190_200/010-second_provider.py adds a second Sistarbanc provider
# that shares the method, so the split leaves two methods with the same code.
#
# Only the state expected AFTER the -u is declared (ADR 0007).

EXPECTED = {
    "payment.method": {
        # With two copies of the method, the xmlid goes to the one of the module's provider.
        # If it points to the second provider, the script took the wrong copy.
        ref("payment_sistarbanc.payment_method_sistarbanc"): {
            "code": "sistarbanc",
            "provider_id": ref("payment_sistarbanc.payment_provider_sistarbanc"),
        },
    },
    "payment.provider": {
        # The second provider survives the jump. If its ref does not resolve, the seed did
        # not run and the case above only covered a single provider.
        ref("upgrade_prepare_demo.second_payment_provider_sistarbanc"): {
            "code": "sistarbanc",
        },
    },
}
