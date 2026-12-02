import logging

_logger = logging.getLogger(__name__)

# Favoritos sobre delivery_status (18), que en 19 pasa a receipt_status con otros
# valores. Los verifica purchase_stock_ux/tests/expected_190.py: el pre-migration
# del modulo tiene que renombrar el campo y traducir los valores del dominio.
CASES = [
    ("filter_pol_delivery_to_receive", "purchase.order.line", "[('delivery_status', '=', 'to receive')]"),
    ("filter_pol_delivery_received", "purchase.order.line", "[('delivery_status', '=', 'received')]"),
    ("filter_pol_delivery_not_no", "purchase.order.line", "[('delivery_status', '!=', 'no')]"),
    ("filter_po_delivery_to_receive", "purchase.order", "[('delivery_status', '=', 'to receive')]"),
    ("filter_po_receipt_pending", "purchase.order", "[('receipt_status', '=', 'pending')]"),
]


def migrate(env):
    if "purchase.order.line" not in env or "delivery_status" not in env["purchase.order.line"]._fields:
        _logger.info("purchase_stock_ux no esta en esta base — no se siembra nada")
        return
    records = [
        {
            "xml_id": "upgrade_prepare_demo.%s" % name,
            "values": {"name": name, "model_id": model, "domain": domain, "user_id": False},
            "noupdate": True,
        }
        for name, model, domain in CASES
    ]
    env["ir.filters"]._load_records(records)
    _logger.info("Seeded %s favorites for the delivery_status rename tests", len(records))
