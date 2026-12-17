import logging

_logger = logging.getLogger(__name__)

# Siembra de modules/base/20.0.0.0/pre-install-out-of-stock-modules.py: deja la base como
# las que tienen purchase_request sin purchase_request_ux, que son la mayoria. Lo verifica
# modules/base/tests/expected_200.py.
#
# La base canonica trae purchase_request_ux instalado, y asi el script no tiene nada que
# marcar y el check da verde sin probarlo. Si no puede armar el caso, falla: un verde sin
# el caso armado no prueba nada.
MODULE = "purchase_request_ux"
NEEDS = "purchase_request"


def migrate(env):
    Module = env["ir.module.module"]
    if not Module.search([("name", "=", NEEDS), ("state", "=", "installed")]):
        raise RuntimeError("%s no esta instalado: no se siembra %s" % (NEEDS, MODULE))
    module = Module.search([("name", "=", MODULE), ("state", "=", "installed")])
    if not module:
        _logger.info("%s ya no esta instalado", MODULE)
        return
    dependents = module.downstream_dependencies().filtered(lambda m: m.state == "installed")
    if dependents:
        names = dependents.mapped("name")
        raise RuntimeError("%s no se puede desinstalar: lo usan %s" % (MODULE, names))
    module.button_immediate_uninstall()
    _logger.info("Uninstalled %s", MODULE)
