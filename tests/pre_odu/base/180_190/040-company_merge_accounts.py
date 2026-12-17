import logging

_logger = logging.getLogger(__name__)

# Company-merge case of base/19.0.0.0/end-migration.py: company B hangs from the
# main company and consolidate_branch_accounts decides what happens with the
# accounts that share a code. Checked by base/tests/expected_190.py.
# Needs the company B and the merge mapping of 035-company_merge_base.py.
#
# The store-to-branch path (030) never reaches this: it does not move the B
# account codes to the parent key, that is done by migrate_json_company_dependent,
# which only runs on a merge. So the merge is seeded for real instead of writing
# the codes by hand.

MODULE = "upgrade_prepare_demo"
COMPANY_XMLID = "%s.company_merge_b" % MODULE
MAIN_ACCOUNT_XMLID = "%s.account_merge_main_not_reconcile" % MODULE
BRANCH_ACCOUNT_XMLID = "%s.account_merge_branch_reconcile" % MODULE

# Same code, name, type and currency; only reconcile differs. The code has a
# header (2.1) and a body, so the renumbered one must stay under 2.1.
CODE = "2.1.9.99.001"
NAME = "Upgrade Merge Reconcile Case"

# Same income account in both companies: the en_US name differs and the name in
# an installed language is the same, so they must be merged. Only the main one
# is monetary, and an income account is never monetary.
LANG = "es_AR"
INCOME_CODE = "99991001"
INCOME_NAME = "Venta de prueba de fusion"
MAIN_INCOME_XMLID = "%s.account_merge_main_income" % MODULE
BRANCH_INCOME_XMLID = "%s.account_merge_branch_income" % MODULE

# Same expense account in both companies: the en_US name is the same, but the
# branch one has a different name in the installed language (like "Fondos en
# transito" for "Transferencia de liquidez"). They must be merged, because the
# en_US name is always compared too.
TRANSLATED_CODE = "99991003"
TRANSLATED_NAME = "Gasto de prueba traducido"
TRANSLATED_BRANCH_NAME = "Otro nombre en el idioma instalado"
MAIN_TRANSLATED_XMLID = "%s.account_merge_main_translated" % MODULE
BRANCH_TRANSLATED_XMLID = "%s.account_merge_branch_translated" % MODULE

# Two cash accounts with a code without dots: never merged, and the branch one
# is renumbered with a suffix.
CASH_CODE = "99991002"
CASH_NAME = "Upgrade Merge Cash Case"
MAIN_CASH_XMLID = "%s.account_merge_main_cash" % MODULE
BRANCH_CASH_XMLID = "%s.account_merge_branch_cash" % MODULE


def migrate(env):
    if "account.account" not in env:
        _logger.info("account is not in this database - nothing to seed")
        return

    company = env.ref(COMPANY_XMLID, raise_if_not_found=False)
    if not company:
        _logger.info("Company B of the merge is not seeded - nothing to seed")
        return
    main_company = env.ref("base.main_company")

    # `code` is company dependent: it is stored under the active company, so each
    # account is loaded with its own company for the merge to find it under B.
    env["account.account"].with_company(main_company)._load_records([{
        "xml_id": MAIN_ACCOUNT_XMLID,
        "values": {
            "name": NAME,
            "code": CODE,
            "account_type": "liability_current",
            "reconcile": False,
            "company_ids": [(6, 0, [main_company.id])],
        },
        "noupdate": True,
    }])
    env["account.account"].with_company(company)._load_records([{
        "xml_id": BRANCH_ACCOUNT_XMLID,
        "values": {
            "name": NAME,
            "code": CODE,
            "account_type": "liability_current",
            "reconcile": True,
            "company_ids": [(6, 0, [company.id])],
        },
        "noupdate": True,
    }])

    if not env["res.lang"].search_count([("code", "=", LANG)]):
        env["res.lang"]._activate_lang(LANG)
    for account_company, xmlid, en_name in (
        (main_company, MAIN_INCOME_XMLID, INCOME_NAME),
        (company, BRANCH_INCOME_XMLID, "Merge test sale"),
    ):
        env["account.account"].with_company(account_company)._load_records([{
            "xml_id": xmlid,
            "values": {
                "name": en_name,
                "code": INCOME_CODE,
                "account_type": "income",
                "company_ids": [(6, 0, [account_company.id])],
            },
            "noupdate": True,
        }])
        env.ref(xmlid).update_field_translations("name", {LANG: INCOME_NAME})
    if "is_monetary" in env["account.account"]._fields:
        env.ref(MAIN_INCOME_XMLID).is_monetary = True

    for account_company, xmlid in (
        (main_company, MAIN_TRANSLATED_XMLID),
        (company, BRANCH_TRANSLATED_XMLID),
    ):
        env["account.account"].with_company(account_company)._load_records([{
            "xml_id": xmlid,
            "values": {
                "name": TRANSLATED_NAME,
                "code": TRANSLATED_CODE,
                "account_type": "expense",
                "company_ids": [(6, 0, [account_company.id])],
            },
            "noupdate": True,
        }])
    env.ref(BRANCH_TRANSLATED_XMLID).update_field_translations(
        "name", {LANG: TRANSLATED_BRANCH_NAME}
    )

    for account_company, xmlid in ((main_company, MAIN_CASH_XMLID), (company, BRANCH_CASH_XMLID)):
        env["account.account"].with_company(account_company)._load_records([{
            "xml_id": xmlid,
            "values": {
                "name": CASH_NAME,
                "code": CASH_CODE,
                "account_type": "asset_cash",
                "company_ids": [(6, 0, [account_company.id])],
            },
            "noupdate": True,
        }])

    _logger.info(
        "Seeded the company-merge accounts case: company %s (ID: %s)", company.name, company.id
    )
