import logging

_logger = logging.getLogger(__name__)

# Case of payment_sistarbanc/20.0.1.0.0/pre-migration.py, checked by payment_sistarbanc/tests/expected_200.py.
#
# WHY SEED: the test base has the Sistarbanc provider of the module, alone with its method. The
# case to cover is a method shared by two providers: in 20 upgrade.odoo.com splits it in one
# copy per provider, and the script has to point the xmlid to the copy of the module's
# provider, not to the other one. The second provider is a copy of the module's one, disabled
# (state is not copied), with the same payment methods.
PROVIDER = "payment_sistarbanc.payment_provider_sistarbanc"
SECOND = "second_payment_provider_sistarbanc"


def migrate(env):
    provider = env.ref(PROVIDER, raise_if_not_found=False)
    if not provider:
        _logger.info("payment_sistarbanc is not in this database - nothing to seed")
        return
    if env["ir.model.data"].search_count([("module", "=", "upgrade_prepare_demo"), ("name", "=", SECOND)]):
        return
    second = provider.copy({"name": "%s (second provider)" % provider.name})
    env["ir.model.data"].create(
        {
            "module": "upgrade_prepare_demo",
            "name": SECOND,
            "model": "payment.provider",
            "res_id": second.id,
            "noupdate": True,
        }
    )
