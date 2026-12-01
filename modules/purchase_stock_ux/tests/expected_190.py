# Test declarativo de la migración 18->19 de purchase_stock_ux.
# Cobertura del remapeo de force_delivered_status (misma que el PR #172):
#
# 18.0: ('no', 'received')  ->  19.0: ('pending', 'partial', 'full')
#   'no'        -> vacío (NULL)
#   'received'  -> 'full'
#   NULL / otro -> sin cambios (preservación)
#
# Solo se declara el estado esperado DESPUÉS del -u (ADR 0007): la base que
# recibimos se da por buena. Los registros llegan por xmlid desde la inyección
# de upgrade-prepare-demo
# (purchase_stock_ux/180_190/010-force_delivered_status_cases.py).
#
# Cada caso lleva su comentario de QUÉ verifica: la rama de la transformación,
# el valor de partida y por qué ese resultado es el correcto.
#
# Y de pre-delivery_status_usages.py: los usos de delivery_status (18) pasan a
# receipt_status (19), con los valores traducidos:
#   'to receive' -> in ['pending', 'partial']
#   'received'   -> in ['full']
#   'no'         -> vacío (False)
# Los siembra tests/pre_odu/purchase_stock_ux/180_190/020-delivery_status_usages.py.

EXPECTED = {
    "purchase.order": {
        # Rama 'no': el valor dejó de existir en el selection de 19, así que el
        # script tiene que vaciarlo. Parte de force_delivered_status = 'no';
        # si quedara algo, el remapeo dejó un valor inválido para 19.
        ref("upgrade_prepare_demo.po_force_delivered_no"): {
            "force_delivered_status": None,
        },
        # Rama 'received': equivale al 'full' de 19 (entregado por completo).
        # Parte de 'received'; es el único caso que cambia de valor en vez de
        # vaciarse, y verifica que el mapeo no lo confunda con 'partial'.
        ref("upgrade_prepare_demo.po_force_delivered_received"): {
            "force_delivered_status": "full",
        },
        # Rama de preservación: la PO nunca tuvo el forzado seteado (NULL) y
        # tiene que seguir así. Verifica que el script no le invente un estado
        # a los registros que no pasan por el remapeo — el falso positivo más
        # probable de este tipo de migración.
        ref("upgrade_prepare_demo.po_force_delivered_null"): {
            "force_delivered_status": None,
        },
    },
    "ir.filters": {
        # Parte de delivery_status = 'to receive' y agrupa por el campo. "Por
        # recibir" en 19 es pendiente o parcial; si queda delivery_status, la UL
        # que limpia favoritos anula la condicion y el filtro deja de filtrar.
        ref("upgrade_prepare_demo.filter_pol_delivery_to_receive"): {
            "domain": "[('receipt_status', 'in', ['pending', 'partial'])]",
            "context": "{'group_by': ['receipt_status']}",
        },
        # Parte de in ['no', 'received'] sobre la orden. 'no' no tiene valor en
        # 19: si no aparece el "= False", se pierden las ordenes sin recepcion.
        ref("upgrade_prepare_demo.filter_po_delivery_no_or_received"): {
            "domain": "['|', ('receipt_status', 'in', ['full']), ('receipt_status', '=', False)]",
        },
        # Preservacion: si cambia, el reemplazo alcanzo favoritos ajenos.
        ref("upgrade_prepare_demo.filter_pol_without_delivery"): {
            "domain": "[('name', 'ilike', 'Upgrade')]",
        },
    },
    "ir.exports.line": {
        # Columna directa sobre la orden. Si sigue con delivery_status, la UL 919
        # la quita de la plantilla.
        ref("upgrade_prepare_demo.export_line_po_delivery_status"): {
            "name": "receipt_status",
        },
        # El campo de la linea por camino. Si no cambia, el camino no se resolvio.
        ref("upgrade_prepare_demo.export_line_pol_delivery_status"): {
            "name": "order_line/receipt_status",
        },
    },
}
