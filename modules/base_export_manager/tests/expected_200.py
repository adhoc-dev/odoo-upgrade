# Test declarativo de scripts/pre_odoo/190_200/020-backup_export_access.py y
# base_export_manager/20.0.1.0.0/end-migration.py en el salto a 20.
#
# En 20 ir.model.access y ir.rule pasan a ir.access, y perm_export nace en True.
# Los scripts le sacan exportar a todos los ir.access del grupo y modelo que en 19
# no podian exportar:
#
#   grupo con ACL sin exportar                  -> False
#   grupo con solo una regla (nunca exportaba)  -> False
#   grupo con ACL que exportaba                 -> True (preservacion)
#
# La siembra (tests/pre_odu/base_export_manager/190_200/010-sale_order_no_export.py)
# instala el modulo y le saca exportar a sale.access_sale_order (vendedor). En 20
# esa ACL no existe: el acceso del vendedor a sale.order es
# sale.sale_order_personal_rule.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007).

EXPECTED = {
    "ir.access": {
        # Rama ACL sin exportar: en 19 el vendedor no podia exportar ventas. Si
        # queda en True, el respaldo no llego o el script corrio antes de que
        # sale creara su ir.access.
        ref("sale.sale_order_personal_rule"): {
            "perm_export": False,
        },
        # Rama regla: en 19 "Todos los documentos" solo tenia la regla
        # sale_order_see_all, que no daba exportar. Si queda en True, las reglas
        # no entraron al respaldo y esos usuarios vuelven a exportar.
        ref("sale.sale_order_see_all"): {
            "perm_export": False,
        },
        # Preservacion: el gerente tiene access_sale_order_manager con exportar en
        # 19. Si queda en False, el script le saco exportar a quien podia.
        ref("sale.sale_order_see_all_1"): {
            "perm_export": True,
        },
    },
}
