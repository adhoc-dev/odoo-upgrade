# Test declarativo de modules/purchase_ux/19.0.0.0/pre-migration.py: los usos de
# price_subtotal_aggregable (campo de purchase_ux que no existe en 19) pasan a
# price_subtotal, que en 19 ya suma al agrupar.
#
#   columna de exportacion directa      -> price_subtotal
#   columna con camino desde la orden   -> order_line/price_subtotal
#   otra columna de la plantilla        -> no se toca (preservacion)
#   medida y orden de un favorito       -> price_subtotal
#
# Los siembra tests/pre_odu/purchase_ux/180_190/010-price_subtotal_aggregable_usages.py.

EXPECTED = {
    "ir.exports.line": {
        # Parte de price_subtotal_aggregable. Si sigue asi, el script no corrio y
        # la UL 919 la quita de la plantilla.
        ref("upgrade_prepare_demo.export_line_pol_subtotal_aggregable"): {
            "name": "price_subtotal",
        },
        # Parte de order_line/price_subtotal_aggregable. Si no cambia, el camino
        # no se resolvio (el campo ya no estaba en ir_model_fields).
        ref("upgrade_prepare_demo.export_line_po_subtotal_aggregable"): {
            "name": "order_line/price_subtotal",
        },
        # Preservacion: si cambia, el reemplazo alcanzo columnas ajenas.
        ref("upgrade_prepare_demo.export_line_pol_product"): {
            "name": "product_id/name",
        },
    },
    "ir.filters": {
        # Parte de la medida y el orden sobre el campo viejo. Si siguen con el
        # campo viejo, el favorito queda roto en 19.
        ref("upgrade_prepare_demo.filter_pol_subtotal_aggregable"): {
            "context": "{'pivot_measures': ['price_subtotal']}",
            "sort": '["price_subtotal desc"]',
        },
    },
}
