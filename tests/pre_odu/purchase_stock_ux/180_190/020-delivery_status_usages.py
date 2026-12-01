import logging

_logger = logging.getLogger(__name__)

# Casos de modules/purchase_stock_ux/19.0.0.0/pre-delivery_status_usages.py, que pasa
# los usos de delivery_status (18) a receipt_status (19) y traduce sus valores. Los
# verifica modules/purchase_stock_ux/tests/expected_190.py.
#
# POR QUE HAY QUE SEMBRAR: ninguna data de prueba trae un favorito ni una
# exportacion con ese campo. _load_records es idempotente: re-correrlo no duplica.

FIELD = "delivery_status"

FILTERS = {
    # Linea pendiente de recibir, como el favorito del cliente.
    "upgrade_prepare_demo.filter_pol_delivery_to_receive": (
        "purchase.order.line",
        "[('delivery_status', '=', 'to receive')]",
        f"{{'group_by': ['{FIELD}']}}",
    ),
    # Orden: un valor que en 19 es vacio ("no") junto a otro que no.
    "upgrade_prepare_demo.filter_po_delivery_no_or_received": (
        "purchase.order",
        "[('delivery_status', 'in', ['no', 'received'])]",
        "{}",
    ),
    # Preservacion: un favorito del mismo modelo que no usa el campo.
    "upgrade_prepare_demo.filter_pol_without_delivery": (
        "purchase.order.line",
        "[('name', 'ilike', 'Upgrade')]",
        "{}",
    ),
}


def migrate(env):
    if "purchase.order.line" not in env or FIELD not in env["purchase.order.line"]._fields:
        _logger.info("purchase_stock_ux (18) no esta en esta base: no se siembra nada")
        return

    env["ir.filters"]._load_records([
        {
            "xml_id": xmlid,
            "values": {"name": xmlid.split(".")[1], "model_id": model, "domain": domain, "context": context},
            "noupdate": True,
        }
        for xmlid, (model, domain, context) in FILTERS.items()
    ])

    env["ir.exports"]._load_records([
        {
            "xml_id": "upgrade_prepare_demo.export_po_delivery_status",
            "values": {"name": "Upgrade: delivery status", "resource": "purchase.order"},
            "noupdate": True,
        },
    ])
    export = env.ref("upgrade_prepare_demo.export_po_delivery_status")
    env["ir.exports.line"]._load_records([
        # Columna directa sobre la orden.
        {
            "xml_id": "upgrade_prepare_demo.export_line_po_delivery_status",
            "values": {"name": FIELD, "export_id": export.id},
            "noupdate": True,
        },
        # El campo de la linea, por camino desde la orden.
        {
            "xml_id": "upgrade_prepare_demo.export_line_pol_delivery_status",
            "values": {"name": f"order_line/{FIELD}", "export_id": export.id},
            "noupdate": True,
        },
    ])
    _logger.info("Seeded filters and an export using %s", FIELD)
