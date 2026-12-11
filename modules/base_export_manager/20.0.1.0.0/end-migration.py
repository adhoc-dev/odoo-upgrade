"""Restore the groups that could not export a model, now on ir.access.

Reads what scripts/pre_odoo/190_200/020-backup_export_access.py backed up on the old database. In
20 perm_export lives on ir.access and is born True, and Odoo turns each ACL and rule of 19 into
ir.access records: all the ones of the group on the model lose export access. End-migration, so it
also reaches the ir.access that modules loaded after this one create from their data.
"""

import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)

BACKUP_TABLE = "ir_model_access_perm_export_bu"


@timed
def migrate(cr, version):
    if not util.table_exists(cr, BACKUP_TABLE):
        _logger.warning("%s does not exist: export access was not restored. Did the pre-odoo run?", BACKUP_TABLE)
        return

    cr.execute(
        SQL(
            """
            UPDATE ir_access a
               SET perm_export = FALSE
              FROM %(backup)s bu
              JOIN ir_model m ON m.model = bu.model
             WHERE a.model_id = m.id
               AND a.group_id = bu.group_id
               AND a.perm_export
            """,
            backup=SQL.identifier(BACKUP_TABLE),
        )
    )
    _logger.info("Removed export access from %s ir.access records", cr.rowcount)

    cr.execute(
        SQL(
            """
            SELECT count(*)
              FROM %(backup)s bu
             WHERE NOT EXISTS (
                       SELECT 1
                         FROM ir_access a
                         JOIN ir_model m ON m.id = a.model_id
                        WHERE m.model = bu.model
                          AND a.group_id = bu.group_id
                   )
            """,
            backup=SQL.identifier(BACKUP_TABLE),
        )
    )
    missing = cr.fetchone()[0]
    if missing:
        _logger.info("%s group and model pairs without export access have no ir.access in 20", missing)
