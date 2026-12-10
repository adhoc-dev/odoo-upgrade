import logging

_logger = logging.getLogger(__name__)

# Casos del diario de cheques rechazados en el salto a 20, que agrega
# account.journal.l10n_latam_rejected_checks. Los marca
# modules/l10n_latam_check_ux/20.0.1.1.0/post-migration.py y los verifica
# modules/l10n_latam_check_ux/tests/expected_200.py.
#
# POR QUE HAY QUE SEMBRAR: el diario de rechazados del plan de cuentas ya esta en la base
# canonica (compania 7, ar_ri), pero no el "Cheques Rechazados" CR99 que creo la migracion
# a 15 ni un diario de rechazados hecho a mano, como el de e-cheq que tienen algunas bases.
#
#   CR99 de efectivo                   -> se marca
#   e-cheq de terceros rechazados      -> no se marca: va a la customer note si tiene cheques
COMPANY = 7
JOURNALS = [
    ("journal_rejected_checks_cr99", {"name": "Cheques Rechazados", "code": "CR99"}),
    ("journal_rejected_echeqs_by_hand", {"name": "E-Cheqs de Terceros Rechazados", "code": "ECR"}),
]


def migrate(env):
    if not env.ref("account.%s_rejected_third_party_check" % COMPANY, raise_if_not_found=False):
        _logger.info("No rejected checks journal of the chart in company %s - not seeding", COMPANY)
        return
    company = env["res.company"].browse(COMPANY)
    env["account.journal"].with_company(company)._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.%s" % name,
                "values": dict(values, type="cash", company_id=company.id),
                "noupdate": True,
            }
            for name, values in JOURNALS
        ]
    )
