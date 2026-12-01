from oba import apply_field_renames, timed


@timed
def migrate(cr, version):
    """Catalog field renames in the jump to 18, where the runner does not add ``always/`` yet."""
    apply_field_renames(cr, version)
