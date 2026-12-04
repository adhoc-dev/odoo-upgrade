# Declarative check of scripts/pre_odoo/190_200/040-drop_followup_amount_residual_column.py.
#
# In 19, account_accountant_ux adds an amount_residual column to the follow-up report without
# an xmlid. Odoo 20 brings its own column with that label and makes (report, label) unique, so
# the pre_odoo drops ours before the base goes to Odoo.
#
# There is no seed: the test base already has the module and its column. The check runs after
# the -u; a green here also says the pass did not abort on that column.
#
# Only the state expected AFTER the -u is declared (ADR 0007).

EXPECTED = {
    "account.report.column": {
        # Odoo's column, in the follow-up report. If it is missing or in another report, Odoo did
        # not load its data over ours.
        ref("account_reports.followup_report_amount_residual"): {
            "report_id": ref("account_reports.followup_report"),
            "expression_label": "amount_residual",
        },
    },
}
