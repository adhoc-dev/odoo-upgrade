import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)

# Backed up by scripts/pre_odoo/190_200/020-backup_res_bank.py.
BANK_TABLE = "res_bank_bu"


@timed
def migrate(cr, version):
    """Install base_bank when the database had banks, and run its scripts to restore them.

    Odoo 20 removed res.bank from base and base_bank defines it again, so a database with banks
    needs it whatever its localization. base_bank is new in 20 and Odoo does not run the scripts of
    a module that is being installed: its post-migration restores the banks.
    """
    if not util.table_exists(cr, BANK_TABLE):
        return
    cr.execute(SQL("SELECT 1 FROM %s LIMIT 1", SQL.identifier(BANK_TABLE)))
    if not cr.fetchone():
        return
    _logger.info("Installing base_bank and running its upgrade scripts to restore the banks")
    util.force_install_module(cr, "base_bank", reason="it takes over res.bank, removed from base in 20")
    util.force_upgrade_of_fresh_module(cr, "base_bank")
