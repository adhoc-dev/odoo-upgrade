import logging

from oba import reattribute_field_xmlids, should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# Same case as scripts/pre_odoo/180_190/030-reattribute_fields.py, again on the jump to 20:
# our modules add these fields to sale.report, sale.subscription.report (enterprise
# sale_subscription) inherits them, and the ORM leaves the xmlid under sale_subscription.
# In 19 they are still the same three. Odoo stops on the first one it finds, one per run.
#
# (model, field, module that declares it)
FIELD_OWNERS = [
    ("sale.subscription.report", "type_id", "sale_order_type"),
    ("sale.subscription.report", "lot_id", "sale_order_lot_selection"),
    ("sale.subscription.report", "product_brand_id", "product_brand"),
]

# Only on the jump to 20 (this folder is already that jump). A field whose module is not
# installed has no xmlid to move, and the helper skips it.
TARGET_VERSION = 20
MODULES = ["sale_subscription"]


@timed
def migrate(cr, version):
    """Give the xmlid of the fields of FIELD_OWNERS back to the module that declares them.

    It modifies the old database, and can not go after the pass: during the pass Odoo takes the
    field as its own, does not find it in its registry and aborts with "you forgot to call
    util.remove_field". It stays in the old database for good.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    reattribute_field_xmlids(cr, FIELD_OWNERS)
