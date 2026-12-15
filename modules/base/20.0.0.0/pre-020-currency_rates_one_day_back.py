import logging

from odoo.tools import SQL

from oba import timed

_logger = logging.getLogger(__name__)

# Far enough from any real rate date, so the first step never hits an existing row.
PARKING_DAYS = 100000


@timed
def migrate(cr, version):
    """Move every currency rate one day back.

    Since 20.0 Odoo uses a rate only for dates after its own date (odoo/odoo@cba671dfb30d);
    in 19 it also used it on the same day. A rate dated the 10th applied on the 10th, and in
    20 it would apply from the 11th. With one day less it keeps applying on the same days.
    The migration of Odoo does not move them.

    All the rates, of every company and without company: the change is in the core.

    In two steps because the unique constraint (name, currency_id, company_id) is checked
    row by row: moving the 10th to the 9th fails while the 9th has not moved yet.

    Runs once, in the jump to 20: a second run would move the rates again.
    """
    _logger.info("Running pre-020-currency_rates_one_day_back of base for version %s", version)
    cr.execute(SQL("UPDATE res_currency_rate SET name = name - %s", PARKING_DAYS))
    cr.execute(SQL("UPDATE res_currency_rate SET name = name + %s", PARKING_DAYS - 1))
    _logger.info("Currency rates moved one day back: %s", cr.rowcount)
