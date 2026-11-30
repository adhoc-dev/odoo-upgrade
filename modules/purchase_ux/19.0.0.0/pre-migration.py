import logging

from odoo.upgrade import util

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # Runs in pre: export paths are resolved through ir_model_fields, where the field still exists.
    _logger.info("Moving price_subtotal_aggregable usages to price_subtotal")
    util.update_field_usage(cr, "purchase.order.line", "price_subtotal_aggregable", "price_subtotal")
