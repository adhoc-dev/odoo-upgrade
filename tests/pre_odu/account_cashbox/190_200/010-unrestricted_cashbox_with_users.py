import logging

_logger = logging.getLogger(__name__)

# Caso de account_cashbox/20.0.1.0.0/pre-migration.py, que al pasar a 20 vacia
# los usuarios permitidos de las cajas sin "Restringir usuarios". Lo verifica
# account_cashbox/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: la demo del modulo trae la caja sin restriccion
# (pop_config_not_restrict), pero sin usuarios. En 19 los usuarios llegaban a
# esa caja desde el formulario del usuario ("Cajas permitidas"): se carga igual,
# del lado del usuario, para que la caja no recalcule y quede como en los
# clientes.
#
# La preservacion va en una caja restringida propia y no en caja_1: la demo de
# otros modulos copia base.user_admin, y cada copia hereda sus cajas, asi que
# caja_1 llega con usuarios que nadie eligio.


def migrate(env):
    if "account.cashbox" not in env or "allowed_cashbox_ids" not in env["res.users"]._fields:
        _logger.info("account_cashbox is not installed - not seeding it")
        return
    cashbox = env.ref("account_cashbox.pop_config_not_restrict", raise_if_not_found=False)
    if not cashbox:
        # Sin la demo no hay caso: lo dice el check como ref ausente
        _logger.info("account_cashbox demo data is not in this database - not seeding it")
        return
    users = env.ref("base.user_admin") | env.ref("account_cashbox.user_demo_invoicing")
    for user in users:
        if cashbox not in user.allowed_cashbox_ids:
            user.allowed_cashbox_ids = [(4, cashbox.id)]
    env["account.cashbox"]._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.cashbox_restricted_with_users",
                "values": {
                    "name": "Caja restringida declarativa",
                    "journal_ids": [(6, 0, [env.ref("account_cashbox.journal_billetera_virtual").id])],
                    "restrict_users": True,
                    "allowed_res_users_ids": [(6, 0, users.ids)],
                },
                "noupdate": True,
            }
        ]
    )
    env.flush_all()
