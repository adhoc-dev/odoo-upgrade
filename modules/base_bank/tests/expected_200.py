# Test declarativo de base_bank en el salto a 20, que saca res.bank de base.
#
# modules/base_bank/20.0.1.0.0/post-migration.py devuelve los bancos que respaldo
# scripts/pre_odoo/190_200/020-backup_res_bank.py en la base 19, con su id y sus xmlids, y el
# banco de cada cuenta. El codigo BCRA y la fusion con el catalogo de 20 los verifica
# modules/l10n_ar_bank/tests/expected_200.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007). La base llega preparada por
# tests/pre_odu/l10n_ar_bank/190_200/010-banks.py. Que los xmlids upgrade_prepare_demo.* de
# los bancos resuelvan ya prueba que se restauraron: el pase de Odoo los borra con el modelo.

EXPECTED = {
    "res.bank": {
        # Banco a mano: vuelve con sus datos de 19. Si el nombre o el BIC vienen vacios, el
        # banco se creo de nuevo en vez de restaurarse.
        ref("upgrade_prepare_demo.bank_by_hand"): {
            "name": "Banco cargado a mano",
            "bic": "MANUAL01",
            "active": True,
        },
        # Preservacion: un banco archivado en 19 sigue archivado.
        ref("upgrade_prepare_demo.bank_archived"): {
            "active": False,
        },
    },
    "res.partner.bank": {
        # Cada cuenta vuelve a su banco. Si el banco viene vacio, se perdio el vinculo del pase.
        ref("upgrade_prepare_demo.account_catalog_bank"): {
            "bank_id": ref("l10n_ar_bank.00007"),
        },
        ref("upgrade_prepare_demo.account_bank_by_hand"): {
            "bank_id": ref("upgrade_prepare_demo.bank_by_hand"),
            "bank_name": "Banco cargado a mano",
        },
        ref("upgrade_prepare_demo.account_bank_archived"): {
            "bank_id": ref("upgrade_prepare_demo.bank_archived"),
        },
    },
}
