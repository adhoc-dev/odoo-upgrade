import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Odoo 20 replaces ir.model.access and ir.rule with ir.access, and the pass drops the perm_export
# column that base_export_manager adds: in 20 the module creates it again on ir_access with default
# True, so every group that could not export a model could export it again. Restored on the other
# side by modules/base_export_manager/20.0.1.0.0/end-migration.py.
BACKUP_TABLE = "ir_model_access_perm_export_bu"


@timed
def migrate(cr, version):
    """Back up the group and model pairs without export access, before the pass.

    One row per pair, not per ACL: base_export_manager lets a group export a model when any of
    its active ACLs on it allows it, and that is what has to survive. Global ACLs and rules (no
    group) are left out, because the module only reads the ones of the groups of the user.

    Record rules count as ACLs without export: in 19 they never gave it, and in 20 they become
    ir.access records that do. A group with only a rule on a model would export it again.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_back_up(cr, BACKUP_TABLE, first_target=20, last_target=20, modules=["base_export_manager"]):
        return

    _logger.info("Backing up the groups without export access into %s", BACKUP_TABLE)
    create_backup(
        cr,
        BACKUP_TABLE,
        """
        SELECT p.group_id, m.model
          FROM (
                SELECT a.group_id, a.model_id, a.perm_export
                  FROM ir_model_access a
                 WHERE a.active
                   AND a.group_id IS NOT NULL
                 UNION ALL
                SELECT g.group_id, r.model_id, FALSE
                  FROM ir_rule r
                  JOIN rule_group_rel g ON g.rule_group_id = r.id
                 WHERE r.active
               ) p
          JOIN ir_model m ON m.id = p.model_id
         GROUP BY p.group_id, m.model
        HAVING NOT bool_or(p.perm_export)
        """,
        primary_key=("group_id", "model"),
    )
