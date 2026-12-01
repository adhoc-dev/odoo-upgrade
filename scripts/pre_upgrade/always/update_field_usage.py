from oba import apply_field_renames, timed


@timed
def migrate(cr, version):
    """Catalog field renames from the jump to 19 on; the jump to 18 runs ``170_180/``, as the runner adds ``always/`` only from 19."""
    apply_field_renames(cr, version)
