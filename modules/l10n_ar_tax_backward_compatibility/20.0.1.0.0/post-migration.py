import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import log_message, timed

_logger = logging.getLogger(__name__)

# The 19 withholding lines of l10n_ar_tax, still there until the old model is removed after the post-migrations.
OLD_TABLE = "l10n_ar_payment_withholding"
NEW_TABLE = "account_payment_withholding_line"
# Old line -> new line, left by the post-migration of l10n_ar_tax 20.0.1.0.0, which runs before this one
# because l10n_ar_tax_backward_compatibility depends on l10n_ar_tax.
MAP_TABLE = "l10n_ar_payment_withholding_map_bu"
COLUMN = "regime_code"


@timed
def migrate(cr, version):
    """Keep the regime of the earnings withholdings of 16/17.

    Those withholdings point to the generic earnings tax, and the applied regime is in a column this
    module added to the 19 lines. l10n_ar_tax moves the lines to account.payment.withholding.line without
    it, and the SICORE TXT of a period of 16/17 would inform the regime of the partner aliquot, or 000,
    instead of the applied one.
    """
    _logger.info("Running post-migration for l10n_ar_tax_backward_compatibility version %s", version)

    if not util.table_exists(cr, OLD_TABLE):
        _logger.info("No %s table: nothing to migrate", OLD_TABLE)
        return
    if not util.column_exists(cr, OLD_TABLE, COLUMN):
        _logger.info("%s has no regime column: nothing to migrate", OLD_TABLE)
        return
    if not util.table_exists(cr, MAP_TABLE):
        log_message(
            cr,
            "%s is missing, so the regime of the 16/17 earnings withholdings was not migrated: "
            "did the post-migration of l10n_ar_tax 20.0.1.0.0 run?" % MAP_TABLE,
            "error",
            module="l10n_ar_tax_backward_compatibility",
        )
        return

    cr.execute(
        SQL(
            """
            UPDATE %(new)s AS new
               SET regime_code = old.regime_code
              FROM %(map)s AS map
              JOIN %(old)s AS old ON old.id = map.old_id
             WHERE new.id = map.new_id
               AND old.regime_code IS NOT NULL
               AND new.regime_code IS NULL
            """,
            new=SQL.identifier(NEW_TABLE),
            map=SQL.identifier(MAP_TABLE),
            old=SQL.identifier(OLD_TABLE),
        )
    )
    _logger.info("%s withholding lines got their regime", cr.rowcount)

    _warn_unmapped(cr)


def _warn_unmapped(cr):
    """A 19 line with regime that l10n_ar_tax did not move keeps its regime only in the old table."""
    cr.execute(
        SQL(
            """
            SELECT array_agg(old.id ORDER BY old.id)
              FROM %(old)s AS old
         LEFT JOIN %(map)s AS map ON map.old_id = old.id
             WHERE map.old_id IS NULL
               AND old.regime_code IS NOT NULL
            """,
            old=SQL.identifier(OLD_TABLE),
            map=SQL.identifier(MAP_TABLE),
        )
    )
    old_ids = cr.fetchone()[0]
    if old_ids:
        log_message(
            cr,
            "%s earnings withholdings of 16/17 were not moved to 20 by l10n_ar_tax, so they lost their regime "
            "(l10n_ar.payment.withholding ids %s)" % (len(old_ids), old_ids),
            "warning",
            module="l10n_ar_tax_backward_compatibility",
        )
