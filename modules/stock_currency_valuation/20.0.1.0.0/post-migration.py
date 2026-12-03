import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import log_message, timed

_logger = logging.getLogger(__name__)

# In 19 the value of a move is always positive, outgoing moves included. In 20 the engine
# stores outgoing moves (is_out) with a negative value, in company currency and in the
# valuation currency alike (stock_currency_valuation's _set_value). Only the positive ones
# change, so a second run touches nothing. One UPDATE that rewrites only those rows: the
# outgoing moves of products valued in a currency, not the whole table.
FLIP_OUTGOING = SQL(
    """
    UPDATE stock_move
       SET value_in_currency = -value_in_currency
     WHERE is_out
       AND value_in_currency > 0
    """
)


@timed
def migrate(cr, version):
    """Turn the value in currency of the outgoing moves negative, as the engine of 20 does.

    It goes by `is_out`, as the engine of 20, and not by the sign of the value in company
    currency, so it does not depend on what the upgrade does with that value. If an outgoing
    move still has a positive value in company currency after the upgrade, the two values
    end up with opposite signs: it is reported, because the closing and the reports of 20
    read that value as negative.
    """
    if not util.column_exists(cr, "stock_move", "value_in_currency"):
        _logger.info("stock_move has no value_in_currency: nothing to turn")
        return
    cr.execute(FLIP_OUTGOING)
    _logger.info("Value in currency turned negative on %s outgoing moves", cr.rowcount)

    cr.execute(
        SQL(
            """
            SELECT id
              FROM stock_move
             WHERE is_out
               AND value > 0
               AND value_in_currency <> 0
             ORDER BY id
            """
        )
    )
    positive = [move_id for (move_id,) in cr.fetchall()]
    if positive:
        log_message(
            cr,
            "%s outgoing moves with a value in currency still have a positive value in company "
            "currency after the upgrade, while 20 stores them negative. Check the upgrade of "
            "stock_account for those moves before delivering the database. First: %s"
            % (len(positive), positive[:20]),
            "warning",
            module="stock_currency_valuation",
        )
