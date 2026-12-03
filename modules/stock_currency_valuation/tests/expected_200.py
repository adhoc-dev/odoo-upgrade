# Test declarativo del salto 19->20 del signo de las salidas de stock_currency_valuation.
#
# 19.0: stock.move.value y value_in_currency van siempre en positivo, también en las salidas.
# 20.0: el motor guarda las salidas (is_out) en negativo, en pesos y en moneda. El valor en
#       moneda lo da vuelta modules/stock_currency_valuation/20.0.1.0.0/post-migration.py; el de
#       pesos lo deja el pase. Cada salida verifica los dos: si solo cierra la moneda, quedaron
#       con signos opuestos y el cierre de 20 los lee mal.
#
# Costo estándar fijo: ARS 150.000 y USD 100 por unidad. Los registros llegan por xmlid desde la
# siembra de tests/pre_odu/stock_currency_valuation/190_200/010-outgoing_sign_cases.py.

EXPECTED = {
    "stock.move": {
        # Entrada de 10 u de un proveedor, sin remito. Rama de preservación: no es salida y queda
        # en positivo. Si viene -1000.0, el script dio vuelta una entrada.
        ref("upgrade_prepare_demo.scv200_move_in"): {
            "value": 1500000.0,
            "value_in_currency": 1000.0,
        },
        # Entrega de 4 u a un cliente: en 19 USD 400 en positivo, en 20 en negativo. Si viene
        # 400.0, el script no corrió; si viene -400.0 y el valor en pesos 600000.0, el pase no
        # dio vuelta los pesos (el script lo avisa como warning en el request).
        ref("upgrade_prepare_demo.scv200_move_out"): {
            "value": -600000.0,
            "value_in_currency": -400.0,
        },
        # Devolución de 2 u al proveedor: también es salida y va en negativo. Si viene 200.0, el
        # script mira el destino del cliente y no is_out.
        ref("upgrade_prepare_demo.scv200_move_return"): {
            "value": -300000.0,
            "value_in_currency": -200.0,
        },
        # Preservación: entrega de un producto sin moneda de valuación. Su valor en moneda es 0 y
        # tiene que seguir en 0.
        ref("upgrade_prepare_demo.scv200_plain_move_out"): {
            "value": -600000.0,
            "value_in_currency": 0.0,
        },
    },
}
