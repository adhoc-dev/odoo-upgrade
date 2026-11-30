import logging

_logger = logging.getLogger(__name__)

# Casos de modules/purchase_ux/19.0.0.0/pre-migration.py, que pasa los usos de
# price_subtotal_aggregable (solo existe en 18) a price_subtotal. Los verifica
# modules/purchase_ux/tests/expected_190.py.
#
# POR QUE HAY QUE SEMBRAR: ninguna data de prueba trae una exportacion ni un
# favorito con ese campo. _load_records es idempotente: re-correrlo no duplica.

FIELD = "price_subtotal_aggregable"


def migrate(env):
    if "purchase.order.line" not in env or FIELD not in env["purchase.order.line"]._fields:
        _logger.info("purchase_ux (18) no esta en esta base: no se siembra nada")
        return

    env["ir.exports"]._load_records([
        {
            "xml_id": "upgrade_prepare_demo.export_pol_subtotal_aggregable",
            "values": {"name": "Upgrade: subtotal aggregable (line)", "resource": "purchase.order.line"},
            "noupdate": True,
        },
        {
            "xml_id": "upgrade_prepare_demo.export_po_subtotal_aggregable",
            "values": {"name": "Upgrade: subtotal aggregable (order)", "resource": "purchase.order"},
            "noupdate": True,
        },
    ])
    line_export = env.ref("upgrade_prepare_demo.export_pol_subtotal_aggregable")
    order_export = env.ref("upgrade_prepare_demo.export_po_subtotal_aggregable")
    env["ir.exports.line"]._load_records([
        # Columna directa sobre la linea, como la plantilla del cliente.
        {
            "xml_id": "upgrade_prepare_demo.export_line_pol_subtotal_aggregable",
            "values": {"name": FIELD, "export_id": line_export.id},
            "noupdate": True,
        },
        # El campo al final de un camino desde la orden.
        {
            "xml_id": "upgrade_prepare_demo.export_line_po_subtotal_aggregable",
            "values": {"name": f"order_line/{FIELD}", "export_id": order_export.id},
            "noupdate": True,
        },
        # Preservacion: otra columna de la misma plantilla.
        {
            "xml_id": "upgrade_prepare_demo.export_line_pol_product",
            "values": {"name": "product_id/name", "export_id": line_export.id},
            "noupdate": True,
        },
    ])

    # Favorito que mide y ordena por el campo.
    env["ir.filters"]._load_records([
        {
            "xml_id": "upgrade_prepare_demo.filter_pol_subtotal_aggregable",
            "values": {
                "name": "Upgrade: subtotal aggregable",
                "model_id": "purchase.order.line",
                "domain": "[]",
                "context": f"{{'pivot_measures': ['{FIELD}']}}",
                "sort": f'["{FIELD} desc"]',
            },
            "noupdate": True,
        },
    ])
    _logger.info("Seeded exports and a filter using %s", FIELD)
