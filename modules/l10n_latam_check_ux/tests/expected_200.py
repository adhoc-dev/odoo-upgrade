# Test declarativo de l10n_latam_check_ux en el salto a 20, que saca res.bank de base.
#
# modules/l10n_latam_check_ux/20.0.1.0.0/post-migration.py le devuelve a cada cheque el banco
# que respaldo scripts/pre_odoo/190_200/020-backup_res_bank.py en la base 19. Los bancos
# vuelven antes, con su id de 19: los verifica modules/base_bank/tests/expected_200.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007). El cheque lo siembra
# tests/pre_odu/l10n_ar_bank/190_200/010-banks.py: toma un cheque de terceros de la base
# canonica y le pone el banco cargado a mano.

EXPECTED = {
    "l10n_latam.check": {
        # Cheque de terceros con banco y sin cuenta: vuelve al banco de 19. Si viene vacio, el
        # banco del cheque se perdio con res.bank.
        ref("upgrade_prepare_demo.check_bank_without_account"): {
            "bank_id": ref("upgrade_prepare_demo.bank_by_hand"),
        },
    },
}
