import logging

_logger = logging.getLogger(__name__)

# Siembra del parametro que sale_order_line_number (19 y anteriores) usaba para numerar las
# lineas del pedido (sale_order_line_number.number_sale_order_line, global). En 20 el modulo se
# da de baja y la numeracion es el ajuste nativo de la compania (res.company.show_sol_numbers),
# asi que el migration script (sale_ux/20.0.0.0/post-migration.py) tiene que pasarlo. Lo verifican
# los tests declarativos (sale_ux/tests/expected_200.py).
#
# El parametro no tiene xmlid ni hace falta el modulo viejo instalado: lo unico que se lee es la
# clave. Se escribe con el ORM generico (search/write/create) y no con set_param, porque esa API
# no existe en todas las versiones.
PARAM = "sale_order_line_number.number_sale_order_line"


def migrate(env):
    if "sale_ux" not in env["ir.module.module"].search([("state", "=", "installed")]).mapped("name"):
        return
    params = env["ir.config_parameter"].sudo()
    param = params.search([("key", "=", PARAM)])
    if param:
        param.value = "True"
    else:
        params.create({"key": PARAM, "value": "True"})
    _logger.info("Seeded %s = True", PARAM)
