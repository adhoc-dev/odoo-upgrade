import logging

_logger = logging.getLogger(__name__)

# Casos de base/0.0.0/end-270-restore_names.py, que en el salto a 20 les devuelve el nombre
# a las cuentas del cliente que el plan de l10n_latam_check pisa.
# Los verifica base/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: el plan de 20 trae "Outstanding Receipts" en 1.1.1.02.003 y
# "Outstanding Payments" en 1.1.1.02.004, y toma la cuenta que ya tenga ese codigo. La base
# canonica no garantiza que el cliente use esos codigos con otro nombre, como szicom.
#
#   cuenta 1.1.1.02.003, "pagos pendientes" del cliente -> conserva su nombre
#   cuenta 1.1.1.02.004, la del banco del cliente       -> conserva su nombre
COMPANY_ID = 7  # Muebleria ARG de la base canonica de 19
# (xmlid name, code, name)
CASES = [
    ("outstanding_case_003", "1.1.1.02.003", "Upgrade case outstanding payments"),
    ("outstanding_case_004", "1.1.1.02.004", "Upgrade case bank"),
]
MODULE = "upgrade_prepare_demo"


def migrate(env):
    company = env["res.company"].browse(COMPANY_ID).exists()
    if not company:
        _logger.info("Company %s is not in this database - nothing to seed", COMPANY_ID)
        return
    Account = env["account.account"].with_company(company)
    xmlids = []
    for xmlid_name, code, name in CASES:
        account = Account.search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
        if account:
            # The chart already uses the code: rename it, so the template changes a visible name.
            account.name = name
        else:
            account = Account.create(
                {
                    "name": name,
                    "code": code,
                    "account_type": "asset_current",
                    "company_ids": [(6, 0, company.ids)],
                }
            )
        xmlids.append({"xml_id": "%s.%s" % (MODULE, xmlid_name), "record": account, "noupdate": True})
    env["ir.model.data"]._update_xmlids(xmlids)
    _logger.info("Seeded %s accounts with the codes of the l10n_latam_check outstanding accounts", len(xmlids))
