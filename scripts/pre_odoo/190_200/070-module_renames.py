from oba import rename_modules, should_run_pre_odoo, timed

# Our modules with a namesake in Odoo 20 enterprise (ours is `_ux` in 20). The real name goes
# back in scripts/pre_upgrade/190_200/module_changes.json.
MODULE_RENAMES = [
    ("account_direct_debit", "account_direct_debit_custom"),
]

# Only on the jump to 20 (this folder is already that jump).
TARGET_VERSION = 20


@timed
def migrate(cr, version):
    """Rename the modules of MODULE_RENAMES in the old database, before the pass.

    It modifies the old database, and can not go after the pass: with the real name, Odoo
    upgrades our module as its own, runs its migration on our data, deletes our views and
    fields, and aborts with "you forgot to call util.remove_field". It stays in the old
    database for good.

    Unlike 180_190, not only on the first hop: no earlier hop renames these modules.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION):
        return
    rename_modules(cr, MODULE_RENAMES)
