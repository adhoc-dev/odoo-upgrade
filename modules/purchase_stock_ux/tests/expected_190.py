# Test declarativo de la migración 18->19 de purchase_stock_ux.
# Cobertura del remapeo de force_delivered_status (misma que el PR #172) y del
# renombre de delivery_status en los favoritos (al final del archivo):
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
    # delivery_status (18) -> receipt_status (19) en los favoritos:
    #   'to receive' -> in ('pending', 'partial')
    #   'received'   -> 'full'
    #   'no'         -> vacío (False)
    # Siembra (favoritos y exportacion): purchase_stock_ux/180_190/020-delivery_status_filters.py.
    "ir.filters": {
        # Rama 'to receive', el caso del favorito de tomalino. Parte de
        # ('delivery_status', '=', 'to receive'); si queda el valor viejo, el
        # favorito no trae ninguna línea, y si queda sin condición, las trae todas.
        ref("upgrade_prepare_demo.filter_pol_delivery_to_receive"): {
            "domain": "[('receipt_status', 'in', ['pending', 'partial'])]",
        },
        # Rama 'received'. Parte de ('delivery_status', '=', 'received'); verifica
        # que el mapeo no lo confunda con 'partial'.
        ref("upgrade_prepare_demo.filter_pol_delivery_received"): {
            "domain": "[('receipt_status', '=', 'full')]",
        },
        # Rama 'no' con operador negativo. Parte de ('delivery_status', '!=', 'no');
        # en 19 la línea sin confirmar queda vacía, así que el valor pasa a False.
        ref("upgrade_prepare_demo.filter_pol_delivery_not_no"): {
            "domain": "[('receipt_status', '!=', False)]",
        },
        # Rama de la orden, donde el campo pasa a ser el nativo de 19. Parte de
        # ('delivery_status', '=', 'to receive') sobre purchase.order.
        ref("upgrade_prepare_demo.filter_po_delivery_to_receive"): {
            "domain": "[('receipt_status', 'in', ['pending', 'partial'])]",
        },
        # Rama de preservación: el favorito ya usaba el receipt_status nativo de
        # 18 con un valor válido en 19. Si cambia, el script tradujo un valor nuevo.
        ref("upgrade_prepare_demo.filter_po_receipt_pending"): {
            "domain": "[('receipt_status', '=', 'pending')]",
        },
        # Rama 'no' junto a otro valor. Parte de in ['no', 'received'] sobre la
        # orden; si falta el False, se pierden las ordenes sin recepcion.
        ref("upgrade_prepare_demo.filter_po_delivery_no_or_received"): {
            "domain": "[('receipt_status', 'in', [False, 'full'])]",
        },
        # Agrupado por el campo. Si el group_by sigue con delivery_status, el
        # favorito falla al abrirlo en 19.
        ref("upgrade_prepare_demo.filter_pol_delivery_group_by"): {
            "context": "{'group_by': ['receipt_status']}",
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
