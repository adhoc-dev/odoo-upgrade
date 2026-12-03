import logging

_logger = logging.getLogger(__name__)

# Sign of the outgoing moves of stock_currency_valuation (19 -> 20). In 19 the value of a move
# is positive, outgoing moves included; in 20 the engine stores outgoing moves negative.
# Cases of stock_currency_valuation/20.0.1.0.0/post-migration.py, checked by
# modules/stock_currency_valuation/tests/expected_200.py:
#   scv200_move_in: 10 u come in from a vendor, without a picking. Incoming: stays positive.
#   scv200_move_out: 4 u go out to a customer. Outgoing: has to turn negative.
#   scv200_move_return: 2 u go back to the vendor. Outgoing too: has to turn negative.
#   scv200_plain_move_out: the same delivery of a product valued in no currency. Its value in
#       currency is 0 and has to stay 0.
#
# Standard cost, so the values do not depend on the rates of the base: ARS 150.000 and USD 100
# per unit. Periodic valuation, so no journal entry (and no stock account) is needed: 19 values
# the move all the same.

PREFIX = "upgrade_prepare_demo.scv200_"
COST_ARS = 150000.0
COST_USD = 100.0


def migrate(env):
    if "standard_price_in_currency" not in env["product.product"]._fields:
        _logger.info("stock_currency_valuation no esta en esta base — no se siembra nada")
        return
    if env.ref(PREFIX + "move_in", raise_if_not_found=False):
        return
    usd = env.ref("base.USD").with_context(active_test=False)
    company = _company(env, usd)
    if not company:
        _logger.info("No hay una compania en otra moneda que USD — no se siembra nada")
        return
    env = env(context=dict(env.context, allowed_company_ids=company.ids))
    usd.active = True
    warehouse = env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)
    stock = warehouse.lot_stock_id
    vendor = env.ref("stock.stock_location_suppliers")
    customer = env.ref("stock.stock_location_customers")

    product = _product(env, company, "product", "Producto en USD (upgrade test)", usd)
    plain = _product(env, company, "plain_product", "Producto sin moneda (upgrade test)", None)

    _move(env, "move_in", product, 10, vendor, stock)
    _move(env, "move_out", product, 4, stock, customer)
    _move(env, "move_return", product, 2, stock, vendor)
    _move(env, "plain_move_in", plain, 10, vendor, stock)
    _move(env, "plain_move_out", plain, 4, stock, customer)


def _company(env, usd):
    """A main company with a warehouse and not in USD; an Argentine RI one first, as the
    customers of the module."""
    candidates = env["stock.warehouse"].search([]).company_id.filtered(
        lambda c: c.currency_id != usd and not c.parent_id
    )
    return candidates.sorted(lambda c: (c.chart_template != "ar_ri", c.currency_id.name != "ARS", c.id))[:1]


def _load(env, model, name, values):
    env[model]._load_records([{"xml_id": PREFIX + name, "values": values, "noupdate": True}])
    return env.ref(PREFIX + name)


def _product(env, company, key, name, currency):
    category = _load(env, "product.category", key + "_categ", {
        "name": name,
        "property_cost_method": "standard",
        "property_valuation": "periodic",
        "valuation_currency_id": currency.id if currency else False,
    })
    product = _load(env, "product.product", key, {
        "name": name, "type": "consu", "is_storable": True, "categ_id": category.id,
    }).with_company(company)
    product.standard_price = COST_ARS
    if currency:
        product.standard_price_in_currency = COST_USD
    return product


def _move(env, key, product, qty, source, dest):
    move = env["stock.move"].create({
        "product_id": product.id,
        "product_uom": product.uom_id.id,
        "product_uom_qty": qty,
        "location_id": source.id,
        "location_dest_id": dest.id,
    })
    move._action_confirm()
    move._action_assign()
    move.quantity = qty
    move.picked = True
    move._action_done()
    env["ir.model.data"]._update_xmlids([{"xml_id": PREFIX + key, "record": move, "noupdate": True}])
    return move
