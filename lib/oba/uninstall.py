"""Remove modules from the end phase of the ``-u`` on, with the ORM caches in step.

Public API: :func:`remove_modules_and_refresh_cache`.
"""

from odoo.upgrade import util


def remove_modules_and_refresh_cache(cr, names):
    """:func:`util.remove_module` for each name, then drop what the ORM cached of the deleted records.

    util deletes with SQL and is meant for the pre and post scripts of ``base``, before the
    caches are built. From the end phase on, the caches still list the deleted groups, rules,
    views and fields, and Odoo fails on them later. The caches are dropped once for all the
    names: they are rebuilt when something reads them. Uses the cache API of 20.0.
    """
    env = util.env(cr)
    # the end scripts before this one write with the ORM and nothing saves them in between
    env.flush_all()
    for name in names:
        util.remove_module(cr, name)
    env.invalidate_all(flush=False)
    env.transaction.invalidate_access_cache()
    # every ormcache container of 20.0: "stable" includes "default", "groups" includes "templates"
    for key in ("stable", "groups", "routing", "assets"):
        env.transaction.invalidate_ormcache(key)
