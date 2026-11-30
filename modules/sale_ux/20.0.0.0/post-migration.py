import logging

from odoo.upgrade import util
from oba import timed

_logger = logging.getLogger(__name__)

# Settings that sale_ux 19 stored as system parameters and that 20 no longer reads.
SHOW_IMAGE_PARAM = "sale_ux.show_product_image_on_report"
UPDATE_PRICES_PARAM = "sale_ux.update_prices_automatically"
# Setting of the sale_order_line_number module, removed in 20 because the numbering is native.
LINE_NUMBER_PARAM = "sale_order_line_number.number_sale_order_line"
FALSE_VALUES = ("", "false", "0", "no")


def migrate_line_numbers(cr):
    """Pass the "Show number in reports" setting of sale_order_line_number to the native one.

    In 19 (and before) the module numbered the order lines when the system parameter
    `sale_order_line_number.number_sale_order_line` was set, for every company. Odoo 20 numbers
    them natively with `res.company.show_sol_numbers` (default False), and sale_ux skips sections
    and notes like the module did, so the result is the same. The databases that had the setting on
    would lose the numbers without this (task 76589). Companies are not touched when the
    parameter was not set. The parameter is deleted afterwards because nothing reads it anymore.
    """
    cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s", [LINE_NUMBER_PARAM])
    row = cr.fetchone()
    enabled = bool(row and row[0] and row[0].strip().lower() not in FALSE_VALUES)

    if enabled:
        if not util.column_exists(cr, "res_company", "show_sol_numbers"):
            # Not "the setting was off": nobody could migrate it. Keep the parameter to retry.
            _logger.warning("res_company.show_sol_numbers does not exist: the line numbering was not migrated")
            return
        cr.execute("UPDATE res_company SET show_sol_numbers = TRUE")
        _logger.info("Line numbers turned on for %s companies", cr.rowcount)

    cr.execute("DELETE FROM ir_config_parameter WHERE key = %s", [LINE_NUMBER_PARAM])


@timed
def migrate(cr, version):
    """Pass the "show product image on the quotation report" setting to the native one.

    In 19 sale_ux showed the product image on the quotation report when the system parameter
    `sale_ux.show_product_image_on_report` was set, for every company. Odoo 20 shows it
    natively with `res.company.display_product_images_on_so` (default False), so without this
    the databases that had the setting on lose the images on the quotations (task 76366).

    The parameter was global: every company gets the same value. Companies are not touched when
    the parameter was not set. The two parameters are deleted afterwards because nothing reads
    them anymore (`sale_ux.update_prices_automatically` went away with the setting that
    recomputed prices when changing the pricelist, which 20 does always).
    """
    _logger.info("Running post-migration for sale_ux version %s", version)

    migrate_line_numbers(cr)

    cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s", [SHOW_IMAGE_PARAM])
    row = cr.fetchone()
    enabled = bool(row and row[0] and row[0].strip().lower() not in FALSE_VALUES)

    if enabled:
        if not util.column_exists(cr, "res_company", "display_product_images_on_so"):
            # Not "the setting was off": nobody could migrate it. Keep the parameter to retry.
            _logger.warning("res_company.display_product_images_on_so does not exist: the setting was not migrated")
            return
        cr.execute("UPDATE res_company SET display_product_images_on_so = TRUE")
        _logger.info("Product images on quotations turned on for %s companies", cr.rowcount)

    cr.execute(
        "DELETE FROM ir_config_parameter WHERE key IN %s",
        [(SHOW_IMAGE_PARAM, UPDATE_PRICES_PARAM)],
    )
