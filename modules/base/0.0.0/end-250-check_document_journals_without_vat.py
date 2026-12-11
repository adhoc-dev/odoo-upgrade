"""Warn about the sale and purchase journals that use documents in a company without a Tax ID.

Posting from one of them fails, and the journal form already says so: the condition is the one
``account_ux`` shows its warning for (``_compute_show_warning_shared_to_branches``). The upgrade
can leave a company like that by itself: ``modules/base/19.0.0.0/end-migration.py`` clears the Tax
ID of a branch it reads as auxiliary and never looks at its journals.

Only a warning: whether the journal stops using documents or the company gets its Tax ID back is
decided by hand.

In ``modules/base/0.0.0`` so it runs on every jump, after the modules are loaded.
"""

from oba import log_message, should_run, timed

# The branch consolidation that can leave this state lands on the jump to 19.
FIRST_TARGET_VERSION = 19


@timed
def migrate(cr, version):
    # Only on a major upgrade, and only where documents exist.
    if not should_run(cr, version, FIRST_TARGET_VERSION, modules=["l10n_latam_invoice_document"]):
        return

    cr.execute(
        """
        SELECT c.id, c.name, c.parent_id, array_agg(j.id ORDER BY j.id)
          FROM account_journal j
          JOIN res_company c ON c.id = j.company_id
          JOIN res_partner p ON p.id = c.partner_id
         WHERE j.type IN ('sale', 'purchase')
           AND j.active
           AND j.l10n_latam_use_documents
           AND COALESCE(p.vat, '') = ''
         GROUP BY c.id, c.name, c.parent_id
         ORDER BY c.id
        """
    )
    companies = [
        "company %s %r%s: journals %s"
        % (company_id, name, " (branch of %s)" % parent_id if parent_id else "", journal_ids)
        for company_id, name, parent_id, journal_ids in cr.fetchall()
    ]
    if companies:
        log_message(
            cr,
            "%s companies have no Tax ID and sale/purchase journals that use documents, so an invoice "
            "posted from them fails: %s" % (len(companies), "; ".join(companies)),
            "warning",
            module="l10n_latam_invoice_document",
        )
