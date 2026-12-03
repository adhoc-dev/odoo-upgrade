import logging

from odoo.upgrade import util

_logger = logging.getLogger(__name__)

OLD_MODEL = "afip.activity"
OLD_TABLE = "afip_activity"
OLD_REL = "res_partner_afip_activity_rel"
NEW_TABLE = "l10n_ar_arca_activity"
NEW_REL = "res_partner_arca_activity_rel"
# Still reads afip.activity in 18; nobody asked for its 19 migration yet, so its data stays.
MENDOZA = "l10n_ar_account_tax_settlement_mendoza"


def migrate(cr, version):
    """Move the partner activities of afip.activity to l10n_ar.arca.activity and drop the old model.

    l10n_ar_ux 19 dropped afip.activity, but its table and ir.model stayed in the
    database. The partner links go to the field l10n_ar_edi_ux defines now, matching
    by code. The old model is removed only when the Mendoza module is not installed.
    """
    if not util.table_exists(cr, OLD_TABLE):
        _logger.info("Table %s does not exist, nothing to migrate", OLD_TABLE)
        return

    if util.table_exists(cr, OLD_REL):
        migrate_partner_activities(cr)

    if util.module_installed(cr, MENDOZA):
        _logger.warning("%s is installed, keeping %s and its data", MENDOZA, OLD_MODEL)
        return

    _logger.info("Removing model %s", OLD_MODEL)
    util.remove_model(cr, OLD_MODEL)
    cr.execute(f"DROP TABLE IF EXISTS {OLD_REL}")


def migrate_partner_activities(cr):
    # Codes linked to a partner but missing in the ARCA catalog
    cr.execute(
        f"""
        INSERT INTO {NEW_TABLE} (code, name, create_uid, create_date, write_uid, write_date)
        SELECT old.code, old.name, 1, now() AT TIME ZONE 'UTC', 1, now() AT TIME ZONE 'UTC'
          FROM {OLD_TABLE} old
         WHERE EXISTS (SELECT 1 FROM {OLD_REL} rel WHERE rel.afip_activity_id = old.id)
           AND NOT EXISTS (SELECT 1 FROM {NEW_TABLE} new WHERE new.code = old.code)
        """
    )
    _logger.info("Created %d activities missing in %s", cr.rowcount, NEW_TABLE)

    cr.execute(
        f"""
        INSERT INTO {NEW_REL} (partner_id, arca_activity_id)
        SELECT rel.partner_id, new.id
          FROM {OLD_REL} rel
          JOIN {OLD_TABLE} old ON old.id = rel.afip_activity_id
          JOIN {NEW_TABLE} new ON new.code = old.code
        ON CONFLICT DO NOTHING
        """
    )
    _logger.info("Linked %d partner activities in %s", cr.rowcount, NEW_REL)
