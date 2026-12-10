import logging

from odoo.tools import SQL, float_compare
from odoo.upgrade import util

from oba import timed

_logger = logging.getLogger(__name__)


@timed
def migrate(cr, version):
    _close_returned_lines(cr)
    _recompute_stale_delivery_status(cr)


def _close_returned_lines(cr):
    """Lower the ordered quantity of the lines with customer returns to what the customer kept.

    Up to 19 sale_stock_ux discounted the returned quantity from the quantity to invoice and
    counted it as delivered, so a return closed the line. In 20 it leaves the line pending, as
    Odoo does, until someone cancels the remaining quantity: without this, every 19 order with a
    return would ask to invoice the returned goods again and show up in "To Deliver" with nothing
    to deliver. The new quantity is ordered - returned, never below what is delivered or still to
    deliver (a line already lowered by hand in 19 would go under it, and so would a second run).
    """
    cr.execute(
        SQL(
            """
            SELECT DISTINCT l.id
              FROM sale_order_line l
              JOIN sale_order o ON o.id = l.order_id
              JOIN stock_move m ON m.sale_line_id = l.id
              JOIN stock_location src ON src.id = m.location_id
             WHERE o.state = 'sale'
               AND l.product_uom_qty > 0
               AND m.state = 'done'
               AND m.to_refund
               AND src.usage = 'customer'
            """
        )
    )
    ids = [row[0] for row in cr.fetchall()]
    if ids:
        # 19 added back the returns made from an exchange replacement: its stored delivered quantity is not net
        util.recompute_fields(cr, "sale.order.line", ["qty_delivered"], ids=ids)
        env = util.env(cr)
        precision = env["decimal.precision"].precision_get("Product Unit")
        lines = env["sale.order.line"].with_context(
            skip_procurement=True, skip_locked_order_line_check=True, tracking_disable=True
        )
        lowered = 0
        for line in util.iter_browse(lines, ids):
            # never below what is delivered or still to deliver: a second run must not lower it again
            to_deliver = sum(
                move.uom_id._compute_quantity(move.product_uom_qty, line.product_uom_id)
                for move in line.move_ids
                if move.state not in ("done", "cancel") and move.location_dest_id.usage == "customer"
            )
            new_qty = max(line.product_uom_qty - line.quantity_returned, line.qty_delivered + to_deliver)
            if float_compare(new_qty, line.product_uom_qty, precision_digits=precision) < 0:
                line.product_uom_qty = new_qty
                lowered += 1
        # the stored values of 19 already discounted the returns: recompute them all, lowered or not
        util.recompute_fields(cr, "sale.order.line", ["qty_to_invoice", "invoice_status", "delivery_status"], ids=ids)
        cr.execute(SQL("SELECT DISTINCT order_id FROM sale_order_line WHERE id IN %s", tuple(ids)))
        util.recompute_fields(cr, "sale.order", ["invoice_status"], ids=[row[0] for row in cr.fetchall()])
        _logger.info("Lowered the ordered quantity of %s of %s sale order lines with returns", lowered, len(ids))

    cr.execute(
        SQL(
            """
            SELECT DISTINCT p.name
              FROM stock_move m
              JOIN stock_picking p ON p.id = m.picking_id
              JOIN stock_location src ON src.id = m.location_id
              JOIN sale_order_line l ON l.id = m.sale_line_id
              JOIN sale_order o ON o.id = l.order_id
             WHERE o.state = 'sale'
               AND m.state NOT IN ('done', 'cancel')
               AND m.to_refund
               AND src.usage = 'customer'
            """
        )
    )
    open_returns = [row[0] for row in cr.fetchall()]
    if open_returns:
        # not validated yet: the script cannot know how much will come back
        _logger.warning("Customer returns still open, check their sale orders by hand: %s", ", ".join(open_returns))


def _recompute_stale_delivery_status(cr):
    """Recompute the delivery status of the lines of confirmed sale orders left as "no".

    sale.order.line.delivery_status is a stored computed field with default "no":
    the lines that already existed when the module was installed kept the
    default instead of being computed. In 19 that only hid the "cancel
    remaining" button; in 20 the native "To Deliver" filter and its dashboard
    card (sale.order.is_unfulfilled) are computed from it, so those orders would
    disappear from them.
    """
    cr.execute(
        SQL(
            """
            SELECT l.id
              FROM sale_order_line l
              JOIN sale_order o ON o.id = l.order_id
             WHERE o.state = 'sale'
               AND l.display_type IS NULL
               AND (l.delivery_status = 'no' OR l.delivery_status IS NULL)
            """
        )
    )
    ids = [row[0] for row in cr.fetchall()]
    _logger.info("Recomputing the delivery status of %s sale order lines", len(ids))
    util.recompute_fields(cr, "sale.order.line", ["delivery_status"], ids=ids)
