import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# Read by modules/l10n_ar_txt_sire/20.0.1.0.0/post-migration.py, on the other side of the upgrade.
BACKUP_TABLE = "res_partner_sire_is_company_bu"
FIRST_TARGET_VERSION = 20
# The foreign partners, the only ones the F2003 reports: "Cliente / Proveedor del Exterior" and
# "Proveedor del Exterior" of l10n_ar. Backing up every partner would copy the whole table for a
# handful of rows.
FOREIGN_RESPONSIBILITY_XMLIDS = ("res_EXT", "res_EXT_Prov")


@timed
def migrate(cr, version):
    """Back up whether each foreign partner is a company, before the database is sent to Odoo.

    Until 19 ``res_partner.is_company`` is a plain boolean, set by whoever loads the contact. In 20
    it is computed and stored (``commercial_partner_id == partner and has_vat``), so the upgrade
    recomputes it and a foreign beneficiary without a tax ID loaded ends up as a natural person.
    The F2003 no longer reads it: it reads ``sire_person_type``, a field of its own that the
    post-migration of l10n_ar_txt_sire fills with what is backed up here (tarea 78163).

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_back_up(cr, BACKUP_TABLE, FIRST_TARGET_VERSION, modules=["l10n_ar_txt_sire"]):
        return

    _logger.info("Backing up is_company of the foreign partners into %s", BACKUP_TABLE)
    rows = create_backup(
        cr,
        BACKUP_TABLE,
        """
        SELECT p.id, p.is_company
          FROM res_partner p
          JOIN ir_model_data d
            ON d.model = 'l10n_ar.afip.responsibility.type'
           AND d.module = 'l10n_ar'
           AND d.res_id = p.l10n_ar_afip_responsibility_type_id
         WHERE d.name IN %s
        """,
        (FOREIGN_RESPONSIBILITY_XMLIDS,),
    )
    _logger.info("Backed up %s foreign partners", rows)
