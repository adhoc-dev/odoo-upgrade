# Test declarativo de stock_account_multicompany_ux/20.0.1.0.0/pre-migration.py.
#
# En 19 el modulo sumaba dos ir.rule globales que solo leen (el stock de todo el
# grupo de matriz y sucursales, para el privilegio Branch Stock) y les sacaba la
# lectura a las dos reglas de compania de stock. En 20 todo eso es ir.access: el
# modulo declara las suyas en security/ir.access.csv y les pone operation 'cud'
# a las de stock desde su xml de seguridad. El script les saca el noupdate a las
# cuatro para que el -u las cargue asi.
#
#   regla de lectura de ubicaciones del modulo -> ir.access global 'r', dominio de grupo
#   regla de lectura de quants del modulo      -> ir.access global 'r', dominio de grupo
#   regla de compania de ubicaciones de stock  -> ir.access global 'cud'
#   regla de compania de quants de stock       -> ir.access global 'cud'
#
# Las anclas son los propios xmlid del modulo y de stock: no hace falta siembra.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007): la base que
# recibimos se da por buena.

GROUP_DOMAIN = (
    "['|', ('company_id', 'in', company_ids + [False]), "
    "('company_id', 'child_of', user._get_branch_stock_root_ids(company_ids))]"
)

EXPECTED = {
    "ir.access": {
        # Regla de 19 que lee las ubicaciones de todo el grupo (global, solo
        # lectura) -> ir.access global de lectura con el mismo dominio. Si queda
        # otra operacion o sin dominio, el -u no cargo el csv: el privilegio deja
        # de ver el stock del grupo, o cualquiera lee las ubicaciones de todas
        # las companias.
        ref("stock_account_multicompany_ux.stock_location_read_rule"): {
            "model_id": ref("stock.model_stock_location"),
            "group_id": None,
            "operation": "r",
            "domain": GROUP_DOMAIN,
        },
        # Lo mismo para los quants: sin esto el usuario con el privilegio no ve
        # las cantidades de las otras companias del grupo.
        ref("stock_account_multicompany_ux.stock_quant_read_rule"): {
            "model_id": ref("stock.model_stock_quant"),
            "group_id": None,
            "operation": "r",
            "domain": GROUP_DOMAIN,
        },
        # Regla de compania de stock sobre ubicaciones: en 19 el modulo le saco
        # la lectura (perm_read = False). Si vuelve a 'crud', se combina con la
        # del modulo y el privilegio deja de ver las ubicaciones de la matriz.
        ref("stock.stock_location_comp_rule"): {
            "operation": "cud",
        },
        # Lo mismo para la regla de compania de stock sobre quants.
        ref("stock.stock_quant_rule"): {
            "operation": "cud",
        },
    },
}
