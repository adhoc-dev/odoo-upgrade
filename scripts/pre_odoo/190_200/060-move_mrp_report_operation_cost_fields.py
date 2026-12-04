import logging

from oba import reattribute_field_xmlids, should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# In 19 mrp_account_enterprise declares these fields; in 20 mrp_workorder_hr_account does, and
# Odoo's scripts leave their xmlids under mrp_account_enterprise. (model, field, module in 20)
FIELD_OWNERS = [
    ("mrp.report", "operation_cost", "mrp_workorder_hr_account"),
    ("mrp.report", "unit_operation_cost", "mrp_workorder_hr_account"),
    ("mrp.report", "expected_operation_cost_unit", "mrp_workorder_hr_account"),
]

# Only on the jump to 20 (this folder is already that jump) and with the report installed.
TARGET_VERSION = 20
MODULES = ["mrp_account_enterprise"]


@timed
def migrate(cr, version):
    """Move the xmlids of FIELD_OWNERS to the module that declares each field in 20.

    It modifies the old database, and can not go after the pass: at the end of its run Odoo
    deletes the xmlids that mrp_account_enterprise no longer declares, and aborts with "you
    forgot to call util.remove_field" when mrp_workorder_hr_account is not installed. Odoo
    only cleans the xmlids of the modules it loads, so under mrp_workorder_hr_account the
    xmlids are left alone, or are the ones Odoo expects when that module is installed. They
    stay in the old database for good.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    reattribute_field_xmlids(cr, FIELD_OWNERS)
