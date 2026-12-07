import logging

_logger = logging.getLogger(__name__)

# El demo de account_direct_debit de 19 deja sus mandatos en un diario bancario sin formato de
# debito. scripts/pre_upgrade/190_200/account_direct_debit_mandates.py saca el tipo de mandato de
# 20 de ese formato, y sin el, el mandato queda sin tipo: Odoo no puede poner el NOT NULL y deja
# un ERROR en el -u. Una base real que debita tiene el formato cargado en el diario: se lo damos.
FORMAT = "cbu_galicia"


def migrate(env):
    Journal = env["account.journal"]
    if "direct_debit_format" not in Journal._fields or "account.direct_debit.mandate" not in env:
        _logger.info("account_direct_debit is not in this database - nothing to seed")
        return
    if FORMAT not in dict(Journal._fields["direct_debit_format"]._description_selection(env)):
        _logger.info("The %s direct debit format is not in this database - nothing to seed", FORMAT)
        return
    journals = env["account.direct_debit.mandate"].search([]).journal_id.filtered(lambda j: not j.direct_debit_format)
    journals.direct_debit_format = FORMAT
    _logger.info("Seeded the %s direct debit format on %s journals with mandates", FORMAT, len(journals))
