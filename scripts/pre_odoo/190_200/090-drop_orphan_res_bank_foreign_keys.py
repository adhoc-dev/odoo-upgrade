import logging

from oba import should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# Only on the jump to 20 (this folder is already that jump): Odoo 20 drops res_bank.
TARGET_VERSION = 20

# Tables that no model uses anymore and still point to res_bank:
#   - account_check_bu: modules/l10n_latam_check/15.0.0.0.0/pre-migration.py renamed the old check
#     table to it and kept it;
#   - import_template: the import.template model of saas_client_account, gone since 13.0.
ORPHAN_TABLES = ["account_check_bu", "import_template"]


@timed
def migrate(cr, version):
    """Drop the foreign keys to ``res_bank`` of the tables in ``ORPHAN_TABLES``.

    Odoo 20 removes res.bank and its upgrade ends with a plain ``DROP TABLE res_bank``. A foreign
    key from a table that Odoo does not know makes the drop fail, and Odoo aborts the whole pass.
    So this can not go after the pass.

    Only the constraints go: the tables and their data stay as they are. The change stays in the
    old database for good.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION):
        return

    cr.execute(
        """
        SELECT format('ALTER TABLE %%s DROP CONSTRAINT %%I', conrelid::regclass, conname),
               conrelid::regclass::text,
               conname
          FROM pg_constraint
         WHERE contype = 'f'
           AND conrelid = ANY(ARRAY(SELECT to_regclass(t) FROM unnest(%s::text[]) t))
           AND confrelid = to_regclass('res_bank')
        """,
        (ORPHAN_TABLES,),
    )
    for statement, table, constraint in cr.fetchall():
        cr.execute(statement)
        _logger.info("Dropped foreign key %s of %s to res_bank", constraint, table)
