import logging

_logger = logging.getLogger(__name__)

MODULE = "upgrade_prepare_demo"

# Lineas de ventas de 19 con devoluciones. En 19 la devolucion cerraba la linea (se
# descontaba de lo a facturar y contaba como entregada); en 20 la deja pendiente, como
# Odoo. Lo verifica sale_stock_ux/tests/expected_200.py despues del -u, contra
# modules/sale_stock_ux/20.0.1.0.0/post-migration.py.
#
#   sol_returned:           10 pedidas y entregadas, 6 devueltas
#   sol_returned_backorder: 10 pedidas, 6 entregadas (backorder de 4), 2 devueltas
CASES = [
    ("so_returned", "sol_returned", None, 6),
    ("so_returned_backorder", "sol_returned_backorder", 6, 2),
]


def _register(env, name, record):
    env["ir.model.data"].create(
        {"module": MODULE, "name": name, "model": record._name, "res_id": record.id, "noupdate": True}
    )


def _validate(picking, qty=None):
    picking.action_assign()
    for move in picking.move_ids:
        move.quantity = move.product_uom_qty if qty is None else qty
    picking.move_ids.picked = True
    picking._action_done()


def migrate(env):
    if "sale.order.line" not in env or "quantity_returned" not in env["sale.order.line"]._fields:
        _logger.info("sale_stock_ux no esta en esta base — no se siembra nada")
        return
    if env.ref(f"{MODULE}.sol_returned", raise_if_not_found=False):
        return
    warehouse = env["stock.warehouse"].search([("company_id", "=", env.company.id)], limit=1)
    product = env["product.product"].create(
        {"name": "Returned sale line", "type": "consu", "is_storable": True, "invoice_policy": "order"}
    )
    env["stock.quant"]._update_available_quantity(product, warehouse.lot_stock_id, 100)
    partner = env["res.partner"].search([], limit=1)
    for order_name, line_name, delivered, returned in CASES:
        order = env["sale.order"].create(
            {
                "partner_id": partner.id,
                "warehouse_id": warehouse.id,
                "order_line": [(0, 0, {"product_id": product.id, "product_uom_qty": 10})],
            }
        )
        # A sale_exception rule of the test base kept the order as a quotation.
        if "ignore_exception" in order._fields:
            order.ignore_exception = True
        result = order.action_confirm()
        if order.state == "draft":
            # The case needs a confirmed order: say what kept it as a quotation.
            _logger.info("%s stayed in draft after action_confirm: %s", order_name, result)
            continue
        delivery = order.picking_ids
        _validate(delivery, delivered)
        wizard = (
            env["stock.return.picking"]
            .with_context(active_id=delivery.id, active_ids=delivery.ids, active_model="stock.picking")
            .create({"picking_id": delivery.id})
        )
        wizard.product_return_moves.quantity = returned
        _validate(env["stock.picking"].browse(wizard.action_create_returns()["res_id"]))
        _register(env, order_name, order)
        _register(env, line_name, order.order_line)
    _logger.info("Seeded %s sale order lines with returns", len(CASES))
