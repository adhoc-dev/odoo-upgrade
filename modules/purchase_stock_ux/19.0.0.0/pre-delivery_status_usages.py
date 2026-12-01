import logging

from odoo.upgrade import util

_logger = logging.getLogger(__name__)

# delivery_status (purchase_stock_ux 18) became receipt_status in 19; "no" is an empty value there.
NEW_VALUES = {"no": [False], "to receive": ["pending", "partial"], "received": ["full"]}
MODELS = ("purchase.order", "purchase.order.line")


def _adapter(leaf, in_or, negated):
    left, op, right = leaf
    olds = right if isinstance(right, (list, tuple)) else [right]
    if op not in ("=", "!=", "in", "not in") or not olds or any(v not in NEW_VALUES for v in olds):
        return [leaf]
    news = []
    for old in olds:
        news += [v for v in NEW_VALUES[old] if v not in news]
    values = [v for v in news if v is not False]
    positive = op in ("=", "in")
    if not values:
        return [(left, "=" if positive else "!=", False)]
    term = (left, "in" if positive else "not in", values)
    if False not in news:
        return [term]
    return ["|", term, (left, "=", False)] if positive else ["&", term, (left, "!=", False)]


def migrate(cr, version):
    # Runs in pre: domain and export paths are resolved through ir_model_fields, where the field still exists.
    _logger.info("Moving delivery_status usages to receipt_status")
    for model in MODELS:
        util.update_field_usage(cr, model, "delivery_status", "receipt_status", domain_adapter=_adapter)
        # The version changes catalog may have renamed the field already, keeping the 18 values.
        util.adapt_domains(cr, model, "receipt_status", "receipt_status", adapter=_adapter)
