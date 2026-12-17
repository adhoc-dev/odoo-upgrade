import logging

_logger = logging.getLogger(__name__)

# Casos de base/0.0.0/end-260-payment_method_line_accounts.py, que en el salto a 20
# le pone cuenta a las lineas de metodo de pago de los diarios de banco y caja que no
# tienen. Los verifica base/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: al crear un diario, Odoo ya le pone cuenta a sus lineas,
# asi que la base canonica no tiene lineas sin cuenta.
#
#   payment_accounts_bank         banco, ninguna linea con cuenta   -> cuenta Outstanding nueva
#   payment_accounts_cash         caja, ninguna linea con cuenta    -> cuenta por defecto del diario
#   payment_accounts_bank_manual  banco, solo la manual de entrada  -> la de la manual en todas
#                                 con cuenta
#
# Las lineas manuales de entrada y salida de cada diario llevan xmlid
# <diario>_manual_in / <diario>_manual_out para que el check las encuentre.

MODULE = "upgrade_prepare_demo"
# (xmlid name, code, type)
JOURNALS = [
    ("payment_accounts_bank", "UPA1", "bank"),
    ("payment_accounts_cash", "UPA2", "cash"),
    ("payment_accounts_bank_manual", "UPA3", "bank"),
]


def migrate(env):
    company = env.company
    accounts = env["account.account"]._load_records(
        [
            {
                "xml_id": "%s.payment_accounts_cash_default" % MODULE,
                "values": {
                    "name": "Upgrade case payment accounts cash",
                    "code": "UPA002",
                    "account_type": "asset_cash",
                    "company_ids": [(6, 0, company.ids)],
                },
                "noupdate": True,
            },
            {
                "xml_id": "%s.payment_accounts_manual" % MODULE,
                "values": {
                    "name": "Upgrade case payment accounts manual",
                    "code": "UPA003",
                    "account_type": "asset_current",
                    "company_ids": [(6, 0, company.ids)],
                },
                "noupdate": True,
            },
        ]
    )
    cash_default, manual_account = accounts

    journals = env["account.journal"]._load_records(
        [
            {
                "xml_id": "%s.%s" % (MODULE, name),
                "values": {
                    "name": "Upgrade case %s" % name.replace("_", " "),
                    "code": code,
                    "type": journal_type,
                    "company_id": company.id,
                    **({"default_account_id": cash_default.id} if journal_type == "cash" else {}),
                },
                "noupdate": True,
            }
            for name, code, journal_type in JOURNALS
        ]
    )

    manual_in = env.ref("account.account_payment_method_manual_in")
    manual_out = env.ref("account.account_payment_method_manual_out")
    xmlids = []
    for (name, _code, _type), journal in zip(JOURNALS, journals):
        lines = journal.inbound_payment_method_line_ids + journal.outbound_payment_method_line_ids
        lines.payment_account_id = False
        line_in = journal.inbound_payment_method_line_ids.filtered(lambda line: line.payment_method_id == manual_in)[:1]
        line_out = journal.outbound_payment_method_line_ids.filtered(lambda line: line.payment_method_id == manual_out)[:1]
        if name == "payment_accounts_bank_manual":
            line_in.payment_account_id = manual_account
        xmlids += [
            {"xml_id": "%s.%s_manual_in" % (MODULE, name), "record": line_in, "noupdate": True},
            {"xml_id": "%s.%s_manual_out" % (MODULE, name), "record": line_out, "noupdate": True},
        ]
    env["ir.model.data"]._update_xmlids(xmlids)
    _logger.info("Seeded %s journals with payment method lines without account", len(JOURNALS))
