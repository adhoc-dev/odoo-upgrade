import logging

from odoo.upgrade import util

_logger = logging.getLogger(__name__)

# delivery_status (18) -> receipt_status (19): 'to receive' splits into pending and partial,
# and an unconfirmed line is left empty.
RECEIPT_STATUS_VALUES = {
    "no": [False],
    "to receive": ["pending", "partial"],
    "received": ["full"],
}


def _receipt_status_adapter(leaf, in_or, negated):
    left, operator, right = leaf
    if operator not in ("=", "!=", "in", "not in"):
        return [leaf]
    values = right if isinstance(right, (list, tuple)) else [right]
    if not any(isinstance(value, str) and value in RECEIPT_STATUS_VALUES for value in values):
        return [leaf]
    new_values = []
    for value in values:
        mapped = RECEIPT_STATUS_VALUES.get(value, [value]) if isinstance(value, str) else [value]
        new_values += [new for new in mapped if new not in new_values]
    positive = operator in ("=", "in")
    if len(new_values) == 1:
        return [(left, "=" if positive else "!=", new_values[0])]
    return [(left, "in" if positive else "not in", new_values)]


def adapt_delivery_status_usage(cr):
    """Lleva las referencias a delivery_status a receipt_status, con los valores de 19.

    En 19 purchase_stock_ux reemplaza delivery_status por receipt_status: en las líneas es
    el mismo campo con otro nombre, y en la orden pasa a ser el campo nativo. La columna
    nueva la calcula el -u; lo que queda viejo son los favoritos, las acciones y demás
    dominios que el cliente armó sobre el campo, que filtran por valores que ya no existen.

    El renombre genérico del catálogo (scripts/pre_upgrade/always/update_field_usage.py)
    corre antes y cambia solo el nombre. Por eso, además del renombre con los valores
    traducidos, se traducen los valores que ya quedaron bajo receipt_status: los de 18 no
    existen en 19, así que un dominio con los valores nuevos no se toca.
    """
    for model in ("purchase.order", "purchase.order.line"):
        util.update_field_usage(
            cr, model, "delivery_status", "receipt_status", domain_adapter=_receipt_status_adapter
        )
        util.adapt_domains(cr, model, "receipt_status", "receipt_status", adapter=_receipt_status_adapter)


def migrate(cr, version):
    """
    Ajuste en force_delivered_status para purchase_order.
    Se ejecuta antes de la actualización del módulo para asegurar que los datos
    sean compatibles con la nueva lógica de la v19.
    """
    _logger.info(
        "Iniciando pre-migración para ajustar force_delivered_status en purchase_order"
    )

    # Nuevo mapeo de estados
    # 'no' -> NULL
    # 'to receive' -> 'pending'
    # 'received' -> 'full'

    query = """
        UPDATE purchase_order
        SET force_delivered_status = CASE
            WHEN force_delivered_status = 'no' THEN NULL
            WHEN force_delivered_status = 'to receive' THEN 'pending'
            WHEN force_delivered_status = 'received' THEN 'full'
            ELSE force_delivered_status
        END
        WHERE force_delivered_status IN ('no', 'to receive', 'received');
    """

    cr.execute(query)
    _logger.info("Se actualizaron %d registros en purchase_order", cr.rowcount)

    _logger.info("Adaptando las referencias a delivery_status en favoritos y dominios")
    adapt_delivery_status_usage(cr)
