"""Point everything that uses the legacy CABA state to the standard one.

Old databases have two "Ciudad Autonoma de Buenos Aires" states: the standard
``base.state_ar_c`` and ``l10n_ar_ux.CABA`` (code ``CAB``), created in 2017 and never
replaced. Taxes of the same jurisdiction that point to different ids are not matched by the
branch merge in ``end-migration.py`` nor by the tax checks, so the merge leaves them apart.

Once nothing points to the legacy state it is deleted; ``res.country.state`` has no ``active``
field, so it cannot be archived. If something still references it, it is kept.
Idempotent: a second run finds nothing that still points to it.
"""

import logging

from odoo.tools import SQL
from odoo.upgrade import util

_logger = logging.getLogger(__name__)

STANDARD_XMLID = ("base", "state_ar_c")
LEGACY_XMLID = ("l10n_ar_ux", "CABA")


def _state_id(cr, xmlid):
    cr.execute(
        SQL(
            """
            SELECT res_id
              FROM ir_model_data
             WHERE module = %s AND name = %s AND model = 'res.country.state'
            """,
            *xmlid,
        )
    )
    row = cr.fetchone()
    return row[0] if row else None


def migrate(cr, version):
    legacy_id = _state_id(cr, LEGACY_XMLID)
    standard_id = _state_id(cr, STANDARD_XMLID)
    if not legacy_id or not standard_id or legacy_id == standard_id:
        return

    _logger.info("Replacing the legacy CABA state %s with %s", legacy_id, standard_id)
    util.replace_record_references_batch(
        cr, {legacy_id: standard_id}, "res.country.state", replace_xmlid=False
    )
    util.delete_unused(cr, "%s.%s" % LEGACY_XMLID)
