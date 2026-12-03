from oba import apply_field_changes, timed


@timed
def migrate(cr, version):
    """Catalog field renames and replaces in the jump to 18, where the runner does not add ``always/`` yet."""
    apply_field_changes(cr, version)
