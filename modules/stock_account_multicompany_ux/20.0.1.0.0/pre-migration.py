import logging

from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)

# The two read rules of the module, ir.access of security/ir.access.csv in 20
MODULE_XMLIDS = [
    "stock_account_multicompany_ux.stock_location_read_rule",
    "stock_account_multicompany_ux.stock_quant_read_rule",
]

# The company rules of stock whose read the module takes away (operation 'cud')
STOCK_XMLIDS = [
    "stock.stock_location_comp_rule",
    "stock.stock_quant_rule",
]


@timed
def migrate(cr, version):
    """Let the -u load the module's stock read rules as 20 declares them.

    In 19 the module added two global ir.rule records that only read, and turned off the
    read of the two company rules of stock. The upgrade of Odoo turns them all into
    ir.access records. If it leaves their xmlids with noupdate, the -u skips both
    security files of the module and the records stay as the upgrade left them.

    stock loads before this module, so its own csv already skipped its two records: the
    security xml of this module sets their operation to 'cud' in this same -u. If one of
    them kept the read, the global accesses add up with AND and a user with the Branch
    Stock privilege loses the stock of the rest of the group again.
    """
    for xmlid in MODULE_XMLIDS + STOCK_XMLIDS:
        _logger.info("Removing noupdate from %s", xmlid)
        util.force_noupdate(cr, xmlid, noupdate=False)
