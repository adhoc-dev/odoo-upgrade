import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)

# The post-migration of this folder reads it, on the other side of the module update.
BACKUP_COLUMN = "previous_value_bu"


@timed
def migrate(cr, version):
    """Keep the value in force before each adjustment.

    In 19 the module stored it in ``product_value.previous_value``. Odoo 20 keeps it in
    ``old_value`` / ``old_cost`` and the module no longer has that field, so its column is
    dropped when the module is updated.
    """
    if not util.column_exists(cr, "product_value", "previous_value"):
        _logger.info("product_value.previous_value does not exist: nothing to keep")
        return
    cr.execute(
        SQL(
            "ALTER TABLE product_value RENAME COLUMN previous_value TO %(backup)s",
            backup=SQL.identifier(BACKUP_COLUMN),
        )
    )
    _logger.info("Renamed product_value.previous_value to %s", BACKUP_COLUMN)
