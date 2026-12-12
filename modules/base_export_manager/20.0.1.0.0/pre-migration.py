"""Keep the -u from rewriting the export lines of module templates whose field 20 removed.

base_export_manager checks the field of every ir.exports.line that is written, and the core does
not. Some Odoo templates still list a field that 20 removed (account_asset lists method_number on
account.asset), so the -u stops at that module with "Field '...' not found in model '...'". The pass
to 20 already dropped those fields from ir_model_fields: a module line whose path no longer resolves
there gets noupdate, and the -u leaves it as it is. Pre-migration, so it runs before the modules
loaded after this one rewrite their templates.
"""

import logging

from odoo.tools import SQL

from oba import timed

_logger = logging.getLogger(__name__)


def _resolves(cr, model, path, relations):
    """Whether each field of ``path`` exists in ir_model_fields, following the relations."""
    if "." in path:
        # base_export_manager does not check these either (".id" and the like).
        return True
    for name in path.split("/"):
        key = (model, name)
        if key not in relations:
            cr.execute(SQL("SELECT relation FROM ir_model_fields WHERE model = %s AND name = %s", model, name))
            row = cr.fetchone()
            relations[key] = row[0] if row else False
        model = relations[key]
        if model is False:
            return False
    return True


@timed
def migrate(cr, version):
    cr.execute(
        SQL(
            """
            SELECT d.id, d.module || '.' || d.name, e.resource, l.name
              FROM ir_model_data d
              JOIN ir_exports_line l ON l.id = d.res_id
              JOIN ir_exports e ON e.id = l.export_id
             WHERE d.model = 'ir.exports.line'
               AND NOT d.noupdate
               AND l.name IS NOT NULL
            """
        )
    )
    relations = {}
    stale = {data_id: xmlid for data_id, xmlid, model, path in cr.fetchall() if not _resolves(cr, model, path, relations)}
    if not stale:
        return
    cr.execute(SQL("UPDATE ir_model_data SET noupdate = TRUE WHERE id = ANY(%s)", list(stale)))
    _logger.info("Export lines of a field that 20 removed, left out of the -u: %s", ", ".join(sorted(stale.values())))
