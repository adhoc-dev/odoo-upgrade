import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import log_message, timed

_logger = logging.getLogger(__name__)

MODULE = "l10n_ar_txt_sire"
# Written by scripts/pre_odoo/always/260-backup_sire_partner_is_company.py, before the upgrade.
PARTNER_BACKUP_TABLE = "res_partner_sire_is_company_bu"


@timed
def migrate(cr, version):
    """Fill sire_person_type of the foreign partners with what the old database said.

    Until 19 the F2003 told a natural person from a legal entity by ``res_partner.is_company``. In
    20 that field is computed and stored (``commercial_partner_id == partner and has_vat``), so the
    upgrade recomputes it and a foreign beneficiary without a tax ID loaded would be reported as a
    natural person, and asked for a birth country and date on top of it. The file now reads
    ``sire_person_type``, a field of the module, and what the old database said is in the table the
    pre-odoo left before the upgrade.
    """
    _logger.info("Running post-migration for l10n_ar_txt_sire version %s", version)
    if not util.table_exists(cr, PARTNER_BACKUP_TABLE):
        # Not "no foreign partners": nobody looked. Leaving them empty without saying so would make
        # the F2003 stop at the first contact, with no clue of why the field is blank.
        log_message(
            cr,
            "The foreign partners were left without 'Tipo de persona SIRE': %s is missing, so what the"
            " old database said about each of them could not be read. Set the field by hand on the"
            " contacts of the F2003, or the file stops at the first one. (Did the pre-odoo run?)"
            % PARTNER_BACKUP_TABLE,
            "warning",
            module=MODULE,
        )
        return

    cr.execute(
        SQL(
            """
            UPDATE res_partner p
               SET sire_person_type = CASE WHEN bu.is_company THEN 'J' ELSE 'F' END
              FROM %(backup)s bu
             WHERE bu.id = p.id
               AND p.sire_person_type IS NULL
            """,
            backup=SQL.identifier(PARTNER_BACKUP_TABLE),
        )
    )
    # A second run finds them filled and changes nothing, and a value corrected by hand is kept.
    _logger.info("Filled sire_person_type of %s foreign partners from %s", cr.rowcount, PARTNER_BACKUP_TABLE)
