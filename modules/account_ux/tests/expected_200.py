# Test declarativo de modules/account_ux/20.0.1.0.0/post-migration.py.
#
# La transformacion: en 20, account_ux suma expense_other a los tipos de cuenta
# no monetarios. is_monetary se guarda, asi que las cuentas que vienen de 19 no se
# recalculan y el script las corrige:
#
#   expense_other monetaria  -> no monetaria
#   otro tipo                -> sin cambios (preservacion)
#
# Las cuentas las siembra tests/pre_odu/account_ux/190_200/010-is_monetary_cases.py.
#
# Tambien el de modules/account_ux/20.0.1.0.0/post-migration.py sobre los pagos: el estado de
# un pago en 20 sigue solo la conciliacion con el banco. En 19 un pago quedaba paid si todas sus
# facturas estaban pagas, aunque el banco no estuviera conciliado, y Odoo lo pasa a reconciled;
# como el estado se guarda y el upgrade no lo recalcula, el script lo manda a paid. Los pagos los
# siembra tests/pre_odu/account_ux/190_200/020-payment_state_cases.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007).

EXPECTED = {
    "account.account": {
        # Rama "expense_other": en 19 nacio monetaria por su tipo. Si sigue en True,
        # el revaluo la toma al tipo de cambio de cierre en vez del historico.
        ref("upgrade_prepare_demo.account_is_monetary_other_expense"): {
            "is_monetary": False,
        },
        # Preservacion: una cuenta de activo corriente es monetaria y tiene que
        # seguir asi. Si queda en False, el script toco cuentas de otro tipo.
        ref("upgrade_prepare_demo.account_is_monetary_current_asset"): {
            "is_monetary": True,
        },
    },
    "account.payment": {
        # El atajo de las facturas pagas: en 19 estaba paid sin conciliar con el banco. Si queda
        # en reconciled, el script no corrio o su filtro dejo afuera un pago sin conciliar.
        ref("upgrade_prepare_demo.payment_paid_not_matched"): {
            "state": "paid",
        },
        # Pago in_process sin conciliar: Odoo lo pasa a paid. Si queda en otro estado, falla el
        # mapeo de Odoo y no el script.
        ref("upgrade_prepare_demo.payment_in_process_not_matched"): {
            "state": "paid",
        },
        # Preservacion: un pago directo a la cuenta del diario (caja) no tiene banco que conciliar y en 19
        # ya traia is_matched verdadero. Si baja a paid, el script no respeto ese valor guardado.
        ref("upgrade_prepare_demo.payment_paid_direct"): {
            "state": "reconciled",
        },
    },
}
