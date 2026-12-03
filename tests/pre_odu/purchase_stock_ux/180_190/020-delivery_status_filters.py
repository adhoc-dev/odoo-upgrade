import logging

_logger = logging.getLogger(__name__)

# Favoritos y una exportacion sobre delivery_status (18), que en 19 pasa a receipt_status
# con otros valores. Los verifica purchase_stock_ux/tests/expected_190.py: el pre-migration
# del modulo tiene que renombrar el campo y traducir los valores del dominio.
CASES = [
    ("filter_pol_delivery_to_receive", "purchase.order.line", "[('delivery_status', '=', 'to receive')]", "{}"),
    ("filter_pol_delivery_received", "purchase.order.line", "[('delivery_status', '=', 'received')]", "{}"),
    ("filter_pol_delivery_not_no", "purchase.order.line", "[('delivery_status', '!=', 'no')]", "{}"),
    ("filter_po_delivery_to_receive", "purchase.order", "[('delivery_status', '=', 'to receive')]", "{}"),
    ("filter_po_receipt_pending", "purchase.order", "[('receipt_status', '=', 'pending')]", "{}"),
    # Un valor que en 19 es vacio ("no") junto a otro que no.
    ("filter_po_delivery_no_or_received", "purchase.order", "[('delivery_status', 'in', ['no', 'received'])]", "{}"),
    # Agrupado por el campo, sin condicion en el dominio.
    ("filter_pol_delivery_group_by", "purchase.order.line", "[]", "{'group_by': ['delivery_status']}"),
]

EXPORT_LINES = [
    # Columna directa sobre la orden.
    ("export_line_po_delivery_status", "delivery_status"),
    # El campo de la linea, por camino desde la orden.
    ("export_line_pol_delivery_status", "order_line/delivery_status"),
]


def migrate(env):
    if "purchase.order.line" not in env or "delivery_status" not in env["purchase.order.line"]._fields:
        _logger.info("purchase_stock_ux no esta en esta base — no se siembra nada")
        return
    records = [
        {
            "xml_id": "upgrade_prepare_demo.%s" % name,
            "values": {"name": name, "model_id": model, "domain": domain, "context": context, "user_id": False},
            "noupdate": True,
        }
        for name, model, domain, context in CASES
    ]
    env["ir.filters"]._load_records(records)

    env["ir.exports"]._load_records([
        {
            "xml_id": "upgrade_prepare_demo.export_po_delivery_status",
            "values": {"name": "Upgrade: delivery status", "resource": "purchase.order"},
            "noupdate": True,
        },
    ])
    export = env.ref("upgrade_prepare_demo.export_po_delivery_status")
    env["ir.exports.line"]._load_records([
        {
            "xml_id": "upgrade_prepare_demo.%s" % name,
            "values": {"name": path, "export_id": export.id},
            "noupdate": True,
        }
        for name, path in EXPORT_LINES
    ])
    _logger.info("Seeded %s favorites and an export for the delivery_status rename tests", len(records))
