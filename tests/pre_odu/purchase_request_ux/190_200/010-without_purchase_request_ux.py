import logging

_logger = logging.getLogger(__name__)

# Siembra de modules/base/20.0.0.0/pre-install-purchase-request-ux.py: deja la base como
# las que tienen purchase_request sin purchase_request_ux, que son la mayoria. Lo verifica
# modules/base/tests/expected_200.py.
#
# La base canonica trae purchase_request_ux instalado, y asi el script no tiene nada que
# marcar y el check da verde sin probarlo.
MODULE = "purchase_request_ux"


def migrate(env):
    module = env["ir.module.module"].search([("name", "=", MODULE), ("state", "=", "installed")])
    if not module:
        _logger.info("%s no esta instalado: no se desinstala", MODULE)
        return
    dependents = module.downstream_dependencies().filtered(lambda m: m.state == "installed")
    if dependents:
        _logger.info("%s no se desinstala porque lo usan %s", MODULE, dependents.mapped("name"))
        return
    module.button_immediate_uninstall()
    _logger.info("Uninstalled %s", MODULE)
