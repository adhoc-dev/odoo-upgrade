"""Warn about the sale and purchase journals that use documents in a company without a Tax ID.

Posting from one of them fails, and the journal form already says so: the condition is the one
``account_ux`` shows its warning for (``_compute_show_warning_shared_to_branches``). The upgrade
can leave a company like that by itself: ``modules/base/19.0.0.0/end-migration.py`` clears the Tax
ID of a branch it reads as auxiliary and never looks at its journals.

Only a warning: whether the journal stops using documents or the company gets its Tax ID back is
decided by hand. The same journals go to the customer note, which asks the customer to define it
on the test database before the real upgrade.

In ``modules/base/0.0.0`` so it runs on every jump, after the modules are loaded.
"""

from oba import add_customer_note, log_message, should_run, timed

# The branch consolidation that can leave this state lands on the jump to 19.
FIRST_TARGET_VERSION = 19

# How many journals the customer note lists; the total above it says how many there are.
SAMPLE = 50

# What the note calls each journal type, in the language it is written in.
JOURNAL_TYPES = {"sale": "Ventas", "purchase": "Compras"}


@timed
def migrate(cr, version):
    # Only on a major upgrade, and only where documents exist.
    if not should_run(cr, version, FIRST_TARGET_VERSION, modules=["l10n_latam_invoice_document"]):
        return

    # One row per journal, because that is what the note lists. account_journal.name is
    # translated, so the column is jsonb.
    cr.execute(
        """
        SELECT c.id, c.name, c.parent_id, j.id, j.name->>'en_US', j.type
          FROM account_journal j
          JOIN res_company c ON c.id = j.company_id
          JOIN res_partner p ON p.id = c.partner_id
         WHERE j.type IN ('sale', 'purchase')
           AND j.active
           AND j.l10n_latam_use_documents
           AND COALESCE(p.vat, '') = ''
         ORDER BY c.id, j.id
        """
    )
    journals = cr.fetchall()

    # The log reads by company, so the warning keeps grouping them.
    by_company = {}
    for company_id, company_name, parent_id, journal_id, _journal_name, _journal_type in journals:
        by_company.setdefault((company_id, company_name, parent_id), []).append(journal_id)
    companies = [
        "company %s %r%s: journals %s"
        % (company_id, name, " (branch of %s)" % parent_id if parent_id else "", journal_ids)
        for (company_id, name, parent_id), journal_ids in by_company.items()
    ]
    if companies:
        log_message(
            cr,
            "%s companies have no Tax ID and sale/purchase journals that use documents, so an invoice "
            "posted from them fails: %s" % (len(companies), "; ".join(companies)),
            "warning",
            module="l10n_latam_invoice_document",
        )

    # Emitted even when empty: the note hides itself on an empty list, and otherwise it would
    # render what an earlier jump left here.
    add_customer_note(
        cr,
        {
            "diarios_documentos_sin_cuit_total": len(journals),
            "diarios_documentos_sin_cuit": [
                {
                    "compania": company_name,
                    "diario": journal_name,
                    "tipo": JOURNAL_TYPES[journal_type],
                }
                for _company_id, company_name, _parent_id, _journal_id, journal_name, journal_type in journals[:SAMPLE]
            ],
        },
    )
