from oba import apply_field_changes, timed


@timed
def migrate(cr, version):
    """Catalog field renames and replaces from the jump to 19 on; the jump to 18 runs ``170_180/``, as the runner adds ``always/`` only from 19."""
    apply_field_changes(cr, version)
