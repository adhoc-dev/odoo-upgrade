# Test declarativo de l10n_latam_check_ux en el salto a 20, que saca res.bank de base.
#
# modules/l10n_latam_check_ux/20.0.1.0.0/post-migration.py le devuelve a cada cheque el banco
# que respaldo scripts/pre_odoo/190_200/020-backup_res_bank.py en la base 19. Los bancos
# vuelven antes, con su id de 19: los verifica modules/base_bank/tests/expected_200.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007). El cheque lo siembra
# tests/pre_odu/l10n_ar_bank/190_200/010-banks.py: toma un cheque de terceros de la base
# canonica y le pone el banco cargado a mano.
#
# modules/l10n_latam_check_ux/20.0.1.1.0/post-migration.py marca los diarios de cheques
# rechazados (l10n_latam_rejected_checks, nuevo en 20):
#
#   diario del plan (xmlid <cia>_rejected_third_party_check) -> marcado
#   "Cheques Rechazados" CR99 de la migracion a 15             -> marcado
#   cualquier otro, aunque se llame "rechazados"               -> sin marcar
#
# Los diarios del plan son de la compania 7 de la base canonica (ar_ri). El CR99 y el de
# e-cheq los siembra tests/pre_odu/l10n_latam_check_ux/190_200/010-rejected_checks_journals.py.
# La lista de la customer note no es el valor de un campo: la cubre
# tests/test_rejected_checks_journals.py.

EXPECTED = {
    "account.journal": {
        # Rama "diario del plan": lo crea el plan de cuentas ar_ri y es el que se ofrece al
        # rechazar. Si queda sin marcar, la compania no puede rechazar cheques hasta que alguien
        # lo marque a mano.
        company_ref(7, "account.rejected_third_party_check"): {
            "l10n_latam_rejected_checks": True,
        },
        # Rama "CR99": lo creo la migracion a 15 y tiene los cheques rechazados de esa epoca.
        # Si queda sin marcar, esos cheques dejan de verse como rechazados.
        ref("upgrade_prepare_demo.journal_rejected_checks_cr99"): {
            "l10n_latam_rejected_checks": True,
        },
        # Rama "otro con nombre de rechazados": un diario de e-cheq rechazados hecho a mano. No
        # se adivina por el nombre; si queda marcado, el script marca diarios que no son suyos.
        ref("upgrade_prepare_demo.journal_rejected_echeqs_by_hand"): {
            "l10n_latam_rejected_checks": None,
        },
        # Preservacion: el diario de cheques en cartera del plan. Si queda marcado, sus cheques
        # pasan a verse como rechazados.
        company_ref(7, "account.third_party_check"): {
            "l10n_latam_rejected_checks": None,
        },
    },
    "l10n_latam.check": {
        # Cheque de terceros con banco y sin cuenta: vuelve al banco de 19. Si viene vacio, el
        # banco del cheque se perdio con res.bank.
        ref("upgrade_prepare_demo.check_bank_without_account"): {
            "bank_id": ref("upgrade_prepare_demo.bank_by_hand"),
        },
    },
}
