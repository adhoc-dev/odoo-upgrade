import logging

from odoo.tools import SQL
from odoo.upgrade import util

_logger = logging.getLogger(__name__)

# Same normalization as _normalized_vat of base/19.0.0.0/end-migration.py:
# '30-12345678-9' and '30123456789' are the same VAT, and '/' is no VAT.
NORMALIZED_VAT = "regexp_replace(upper(coalesce(%s.vat, '')), '[^A-Z0-9]', '', 'g')"


def _copy_cit_key_to_parent(cr):
    """Copy the ARBA CIT of a branch to its parent when they share the VAT and the parent has none.

    base/19.0.0.0/end-migration.py turns companies into branches, but the CIT
    (res.company.arba_cit) stays where it was. From 19 the CIT is looked up
    going up the parents of the same legal entity, never down (task #76296),
    so if the withholding agent was the company that became the branch, the
    parent is left without CIT. Same gap as the COT key, which
    l10n_ar_stock/19.0.0.0/end-migration.py fills for the remitos.

    Only between companies with the same VAT: the CIT is the password of that
    VAT at ARBA, so a branch of another legal entity keeps it for itself.
    Only fills an empty CIT and never overwrites one. If the branches of a
    parent have different keys, it does not choose: it leaves it in the log.
    Goes up one level per pass, so a key two levels down reaches the top.
    """
    if not util.column_exists(cr, "res_company", "arba_cit"):
        _logger.info("res_company.arba_cit does not exist, nothing to do")
        return

    query = SQL(
        """
        SELECT parent.id, parent.name, array_agg(DISTINCT branch.arba_cit)
          FROM res_company branch
          JOIN res_partner branch_partner ON branch_partner.id = branch.partner_id
          JOIN res_company parent ON parent.id = branch.parent_id
          JOIN res_partner parent_partner ON parent_partner.id = parent.partner_id
         WHERE COALESCE(branch.arba_cit, '') != ''
           AND COALESCE(parent.arba_cit, '') = ''
           AND %(branch_vat)s != ''
           AND %(branch_vat)s = %(parent_vat)s
      GROUP BY parent.id, parent.name
        """,
        branch_vat=SQL(NORMALIZED_VAT % "branch_partner"),
        parent_vat=SQL(NORMALIZED_VAT % "parent_partner"),
    )
    skipped = set()
    while True:
        cr.execute(query)
        rows = [row for row in cr.fetchall() if row[0] not in skipped]
        if not rows:
            return
        for parent_id, parent_name, keys in rows:
            if len(keys) > 1:
                skipped.add(parent_id)
                _logger.info(
                    "The branches of %s (%s) have %s different ARBA CIT keys: none is copied",
                    parent_name,
                    parent_id,
                    len(keys),
                )
                continue
            cr.execute(
                SQL(
                    "UPDATE res_company SET arba_cit = %s WHERE id = %s AND COALESCE(arba_cit, '') = ''",
                    keys[0],
                    parent_id,
                )
            )
            _logger.info("ARBA CIT copied to %s (%s) from its branch", parent_name, parent_id)


def migrate(cr, version):
    _logger.info("Running end-migration of l10n_ar_ux for version %s", version)
    _copy_cit_key_to_parent(cr)
