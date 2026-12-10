import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Odoo 20 replaces ir.model.access with ir.access, and the pass drops the perm_export column that
# base_export_manager adds: in 20 the module creates it again on ir_access with default True, so
# every group that could not export a model could export it again. Restored on the other side by
# modules/base_export_manager/20.0.1.0.0/post-migration.py.
BACKUP_TABLE = "ir_model_access_perm_export_bu"


@timed
def migrate(cr, version):
    """Back up the group and model pairs without export access, before the pass.

    One row per pair, not per ACL: base_export_manager lets a group export a model when any of
    its active ACLs on it allows it, and that is what has to survive. Global ACLs (no group) are
    left out, because the module only reads the ACLs of the groups of the user.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_back_up(cr, BACKUP_TABLE, first_target=20, last_target=20, modules=["base_export_manager"]):
        return

    _logger.info("Backing up the groups without export access into %s", BACKUP_TABLE)
    create_backup(
        cr,
        BACKUP_TABLE,
        """
        SELECT a.group_id, m.model
          FROM ir_model_access a
          JOIN ir_model m ON m.id = a.model_id
         WHERE a.active
           AND a.group_id IS NOT NULL
         GROUP BY a.group_id, m.model
        HAVING NOT bool_or(a.perm_export)
        """,
        primary_key=("group_id", "model"),
    )
