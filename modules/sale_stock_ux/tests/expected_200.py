# Test declarativo de sale_stock_ux/20.0.1.0.0/post-migration.py en el salto a 20.
#
# Las transformaciones:
# 1. Recalcula sale.order.line.delivery_status en las lineas de ventas
#    confirmadas que tienen guardado 'no' (el default con que quedaron las
#    lineas que ya existian al instalar el modulo).
#
#   guardada en 'no', con algo para entregar   -> 'to deliver'
#   guardada en 'no', venta forzada a 'no'      -> 'no' (preservacion)
#
#    La siembra (tests/pre_odu/sale_stock_ux/190_200/010-stale_delivery_status.py)
#    deja las dos lineas con 10 pedidas, nada entregado y 'no' guardado por SQL.
#
# 2. Baja la cantidad pedida de las lineas con devoluciones a lo que se quedo el
#    cliente: pedido - devuelto, nunca por debajo de lo entregado. En 19 la
#    devolucion cerraba la linea; en 20 la deja pendiente, como Odoo.
#
#   10 entregadas, 6 devueltas                 -> pedido 4, entregada
#   6 de 10 entregadas (backorder 4), 2 devueltas -> pedido 8, falta entregar 4
#
#    La siembra es tests/pre_odu/sale_stock_ux/190_200/020-returned_lines.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007).

EXPECTED = {
    "sale.order.line": {
        # Rama del recalculo: partia de 'no' con 10 unidades sin entregar. Si
        # sigue en 'no', el script no la recalculo y la venta no aparece en el
        # filtro "To Deliver" ni en la tarjeta del tablero.
        # El compute da 'no' solo con la venta sin confirmar o forzada: si alguno
        # de los dos cambio en el pase, el recalculo no tenia como dar 'to deliver'.
        ref("upgrade_prepare_demo.sol_stale_to_deliver"): {
            "delivery_status": "to deliver",
            "state": "sale",
            "order_id.force_delivery_status": None,
        },
        # Preservacion: partia de 'no' y la venta esta forzada a "Nada para
        # entregar". Si pasa a 'to deliver', el recalculo ignoro el forzado.
        ref("upgrade_prepare_demo.sol_stale_forced_no"): {
            "delivery_status": "no",
        },
        # Devolucion de 6 sobre 10 entregadas. Si sigue en 10, el script no la
        # bajo: la venta pide facturar lo devuelto y aparece en "To Deliver".
        ref("upgrade_prepare_demo.sol_returned"): {
            "product_uom_qty": 4.0,
            "qty_delivered": 4.0,
            "qty_to_invoice": 4.0,
            "delivery_status": "full",
        },
        # Con backorder de 4: baja a 8 y no por debajo. Si queda en 4, el script
        # dejo afuera lo que falta entregar y el backorder se cancelaria.
        ref("upgrade_prepare_demo.sol_returned_backorder"): {
            "product_uom_qty": 8.0,
            "qty_delivered": 4.0,
            "qty_to_invoice": 8.0,
            "delivery_status": "to deliver",
        },
    },
}
