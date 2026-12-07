# Test declarativo de account_payment_pro en el salto a 20.
#
# En 20 el importe de un pago es el bruto y `withhold` dice que hace el pago con el: `payment`
# sin retenciones, `withhold` si el neto es cero, `withhold_pay` si no. La columna es nueva y,
# al crearse, todavia no estan las lineas de retencion de 20: todos los pagos quedan como
# `payment`. modules/account_payment_pro/20.0.1.0.0/end-migration.py la fija despues del post de
# l10n_ar_tax, que crea esas lineas y pasa el importe a bruto.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007). El pago lo marca
# tests/pre_odu/account_payment_pro/190_200/010-payment_with_withholdings.py: uno de los pagos
# con retenciones de la base canonica. Los demas casos (neto cero, moneda extranjera, borradores)
# los cubre modules/account_payment_pro/tests/test_withholding_mode_to_20.py.

EXPECTED = {
    "account.payment": {
        # Pago publicado con retenciones y neto mayor a cero. Si queda en `payment`, el script no
        # corrio o corrio antes de que estuvieran las lineas de retencion.
        ref("upgrade_prepare_demo.payment_with_withholdings"): {
            "withhold": "withhold_pay",
        },
    },
}
