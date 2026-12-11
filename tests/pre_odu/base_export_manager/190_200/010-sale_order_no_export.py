import logging

_logger = logging.getLogger(__name__)

# Caso del respaldo de perm_export de base_export_manager (19 -> 20). En 20
# ir.model.access y ir.rule pasan a ir.access y perm_export nace en True; los
# scripts (scripts/pre_odoo/190_200/020-backup_export_access.py y
# base_export_manager/20.0.1.0.0/end-migration.py) se lo vuelven a sacar a los
# grupos que no podian exportar. Lo verifica
# base_export_manager/tests/expected_200.py.
#
# La base no trae el modulo instalado, asi que se instala aca. Despues se le
# saca exportar a la ACL del vendedor sobre sale.order. Por SQL porque el
# registry de este env es el de antes de instalar. Idempotente.


def migrate(env):
    if "sale.order" not in env:
        return
    Module = env["ir.module.module"]
    module = Module.search([("name", "=", "base_export_manager")])
    if not module:
        Module.update_list()
        module = Module.search([("name", "=", "base_export_manager")])
    if not module:
        _logger.warning("base_export_manager is not in the addons path: export access not seeded")
        return
    if module.state != "installed":
        module.button_immediate_install()
    acl_id = env["ir.model.data"]._xmlid_to_res_id("sale.access_sale_order")
    env.cr.execute("UPDATE ir_model_access SET perm_export = FALSE WHERE id = %s", (acl_id,))
