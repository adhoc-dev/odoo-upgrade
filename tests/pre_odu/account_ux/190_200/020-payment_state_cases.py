import logging

_logger = logging.getLogger(__name__)

# Casos de modules/account_ux/20.0.1.0.0/post-migration.py, que manda a paid los pagos
# reconciled sin conciliar con el banco. Los verifica account_ux/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: la base canonica trae pagos por la demo, sin xmlid, y ninguno nace
# como el de 19 que nos interesa. En 19 un pago quedaba paid si todas sus facturas estaban pagas,
# aunque su movimiento del banco no estuviera conciliado. No se crea ningun pago: se le pone un
# xmlid a uno que ya existe y, para el primer caso, se lo deja en ese estado de 19.
#
#   paid sin conciliar (el atajo de las facturas pagas)  -> paid  (En proceso)
#   in_process sin conciliar                              -> paid  (En proceso)
#   paid directo a la cuenta del diario, caja (preservacion) -> reconciled
#
# El segundo y el tercero le piden a Odoo el mapeo de estados del salto: in_process pasa a paid y
# paid a reconciled. Si el check los marca, el que no se cumple es ese mapeo.
MODULE = "upgrade_prepare_demo"


def _tagged_ids(env):
    return env["ir.model.data"].search([("module", "=", MODULE), ("model", "=", "account.payment")]).mapped("res_id")


def _pick(env, domain):
    """First payment with a journal entry that matches the domain and is not tagged yet."""
    return env["account.payment"].search(
        [("move_id", "!=", False), ("id", "not in", _tagged_ids(env))] + domain, order="id", limit=1
    )


def _tag(env, name, payment):
    env["ir.model.data"].create(
        {"module": MODULE, "name": name, "model": "account.payment", "res_id": payment.id, "noupdate": True}
    )
    _logger.info("Seeded %s on account.payment %s", name, payment.id)


def _seeded(env, name):
    return env["ir.model.data"].search_count([("module", "=", MODULE), ("name", "=", name)])


def migrate(env):
    if "is_matched" not in env["account.payment"]._fields:
        _logger.info("account.payment has no is_matched in this database - nothing to seed")
        return

    if not _seeded(env, "payment_paid_not_matched"):
        payment = _pick(env, [("state", "=", "in_process"), ("is_matched", "=", False)])
        if payment:
            # The state 19 left behind when all the invoices were paid: paid with the bank unmatched.
            env.cr.execute("UPDATE account_payment SET state = 'paid' WHERE id = %s", (payment.id,))
            payment.invalidate_recordset(["state"])
            _tag(env, "payment_paid_not_matched", payment)
        else:
            _logger.info("No in_process payment without bank match - not seeding payment_paid_not_matched")

    if not _seeded(env, "payment_in_process_not_matched"):
        payment = _pick(env, [("state", "=", "in_process"), ("is_matched", "=", False)])
        if payment:
            _tag(env, "payment_in_process_not_matched", payment)
        else:
            _logger.info("No second in_process payment without bank match - not seeding it")

    if not _seeded(env, "payment_paid_direct"):
        # A cash journal payment goes straight to its account, so in 19 is_matched is true without a bank match.
        payment = _pick(env, [("state", "=", "paid"), ("is_matched", "=", True), ("journal_id.type", "=", "cash")])
        if payment:
            _tag(env, "payment_paid_direct", payment)
        else:
            _logger.info("No paid payment of a cash journal - not seeding payment_paid_direct")
