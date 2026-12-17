import logging
from datetime import date, timedelta

from odoo import fields

_logger = logging.getLogger(__name__)

# Cases of scripts/pre_odoo/190_200/030-backup_followup_levels.py and
# modules/base/0.0.0/end-230-followup_levels.py. Checked by modules/base/tests/expected_200.py.
#
# WHY WE SEED: the demo has two levels of the main company, both manual, and no journal item
# with a level, so no company "used an automatic level in the last 180 days". We need:
#   - the main company with an automatic level used by an open invoice, a manual level that
#     sends a mail and a manual level without media;
#   - a company with an automatic level that was never used, behind a manual one;
#   - a branch of the main company without levels, with an open invoice on a level of its parent;
#   - a company that only used manual levels: another branch, with its own level and invoice
#     (a new company that is not a branch has no chart of accounts to invoice with);
#   - in the main company, a manual level that sends an SMS and one that only creates an activity;
#   - in the first branch, an invoice in two installments on a manual level of its parent, with
#     fixed dates, so the check can declare the last_auto_reminder the script gives it: the lowest
#     due date plus the days of the level copied to the branch. Not like the other invoices: in
#     the runbot pass the script set that date on 1 of the 3, so the pass sets it on some (which
#     ones is not verified), and a date set by the pass is kept;
#   - in the main company, a manual level that sends a mail and already schedules its own
#     activity, with followers (the +1 «ALERTA» of electricidadcanning), so the customer note
#     shows that row and the count of levels with followers;
#   - a contact with «Reminders: Manual», for the count of manual contacts of the customer note.
# The delays (-11, 1, 11 to 14) are not in the demo: they are unique per company.

# Fixed, unlike the other invoices: modules/base/tests/expected_200.py declares the date that
# comes out of it.
INSTALLMENTS_DATE = date(2026, 1, 5)


def migrate(env):
    if (
        "account_followup.followup.line" not in env
        or "auto_execute" not in env["account_followup.followup.line"]._fields
    ):
        _logger.info("account_followup of 19.0 is not in this database - not seeding it")
        return
    main = env.ref("base.main_company")
    blocked = env["res.company"]._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.company_followup_blocked",
                "values": {"name": "Seguimiento frenado"},
                "noupdate": True,
            }
        ]
    )
    branch = _branch(
        env,
        main,
        "company_followup_branch",
        "Seguimiento sucursal",
        "journal_followup_branch",
        "Ventas sucursal seguimiento",
        "SSEG",
    )
    manual = _branch(
        env,
        main,
        "company_followup_manual",
        "Seguimiento manual",
        "journal_followup_manual",
        "Ventas manual seguimiento",
        "SMAN",
    )
    template = env.ref("account_followup.demo_followup_email_template_2", raise_if_not_found=False)
    template = template.id if template else False
    env["account_followup.followup.line"]._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.%s" % name,
                "values": dict(values, mail_template_id=template),
                "noupdate": True,
            }
            for name, values in (
                (
                    "followup_main_manual_mail",
                    {
                        "company_id": main.id,
                        "name": "Aviso previo (seguimiento)",
                        "delay": -11,
                        "auto_execute": False,
                        "send_email": True,
                    },
                ),
                (
                    "followup_main_automatic",
                    {
                        "company_id": main.id,
                        "name": "Reclamo automático (seguimiento)",
                        "delay": 11,
                        "auto_execute": True,
                        "send_email": True,
                    },
                ),
                (
                    "followup_main_no_media",
                    {
                        "company_id": main.id,
                        "name": "Compuerta (seguimiento)",
                        "delay": 12,
                        "auto_execute": False,
                        "send_email": False,
                    },
                ),
                (
                    "followup_main_manual_sms",
                    {
                        "company_id": main.id,
                        "name": "Aviso por SMS (seguimiento)",
                        "delay": 13,
                        "auto_execute": False,
                        "send_email": False,
                        "send_sms": True,
                    },
                ),
                (
                    "followup_main_activity",
                    {
                        "company_id": main.id,
                        "name": "Llamado (seguimiento)",
                        "delay": 14,
                        "auto_execute": False,
                        "send_email": False,
                        "create_activity": True,
                        "activity_summary": "Llamar al cliente",
                    },
                ),
                (
                    "followup_main_manual_mail_activity",
                    {
                        "company_id": main.id,
                        "name": "Alerta (seguimiento)",
                        "delay": 1,
                        "auto_execute": False,
                        "send_email": True,
                        "create_activity": True,
                        "activity_summary": "ALERTA",
                        "additional_follower_ids": [(6, 0, [env.ref("base.user_admin").id])],
                    },
                ),
                (
                    "followup_manual_mail",
                    {
                        "company_id": manual.id,
                        "name": "Reclamo manual (seguimiento)",
                        "delay": 11,
                        "auto_execute": False,
                        "send_email": True,
                    },
                ),
                (
                    "followup_blocked_manual_mail",
                    {
                        "company_id": blocked.id,
                        "name": "Aviso previo (frenado)",
                        "delay": -11,
                        "auto_execute": False,
                        "send_email": True,
                    },
                ),
                (
                    "followup_blocked_automatic",
                    {
                        "company_id": blocked.id,
                        "name": "Reclamo automático (frenado)",
                        "delay": 11,
                        "auto_execute": True,
                        "send_email": True,
                    },
                ),
            )
        ]
    )
    env["res.partner"]._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.partner_followup_manual",
                "values": {"name": "Recordatorios manuales (seguimiento)", "followup_reminder_type": "manual"},
                "noupdate": True,
            }
        ]
    )
    automatic = env.ref("upgrade_prepare_demo.followup_main_automatic")
    _invoice(env, "upgrade_prepare_demo.followup_invoice_main", main, automatic)
    _invoice(env, "upgrade_prepare_demo.followup_invoice_branch", branch, automatic)
    _invoice(
        env,
        "upgrade_prepare_demo.followup_invoice_manual",
        manual,
        env.ref("upgrade_prepare_demo.followup_manual_mail"),
    )
    _invoice(
        env,
        "upgrade_prepare_demo.followup_invoice_branch_installments",
        branch,
        env.ref("upgrade_prepare_demo.followup_main_no_media"),
        invoice_date=INSTALLMENTS_DATE,
        payment_term=_two_installments(env),
    )


def _branch(env, parent, name, label, journal, journal_label, code):
    """A branch of ``parent`` that can invoice: its own sale journal, the accounts of its parent."""
    # Not again through _load_records: writing parent_id, even the same one, raises in 19.0.
    branch = env.ref("upgrade_prepare_demo.%s" % name, raise_if_not_found=False) or env["res.company"]._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.%s" % name,
                "values": {"name": label, "parent_id": parent.id},
                "noupdate": True,
            }
        ]
    )
    # A new branch has no journals: it posts its invoice on one of its own, with the income
    # account of its parent, whose chart it shares.
    income = (
        env["account.journal"]
        .search([("type", "=", "sale"), ("company_id", "=", parent.id)], limit=1)
        .default_account_id
    )
    env["account.journal"]._load_records(
        [
            {
                "xml_id": "upgrade_prepare_demo.%s" % journal,
                "values": {
                    "name": journal_label,
                    "code": code,
                    "type": "sale",
                    "company_id": branch.id,
                    "default_account_id": income.id,
                },
                "noupdate": True,
            }
        ]
    )
    # Nor a receivable account for the partner: the one of its parent.
    partner = env.ref("base.res_partner_2")
    if not partner.with_company(branch).property_account_receivable_id:
        partner.with_company(branch).property_account_receivable_id = partner.with_company(
            parent
        ).property_account_receivable_id
    return branch


def _two_installments(env):
    """A payment term of two installments, at 10 and 40 days."""
    xmlid = "upgrade_prepare_demo.followup_term_two_installments"
    return env.ref(xmlid, raise_if_not_found=False) or env["account.payment.term"]._load_records(
        [
            {
                "xml_id": xmlid,
                "values": {
                    "name": "Dos cuotas (seguimiento)",
                    "line_ids": [
                        (0, 0, {"value": "percent", "value_amount": 50, "delay_type": "days_after", "nb_days": days})
                        for days in (10, 40)
                    ],
                },
                "noupdate": True,
            }
        ]
    )


def _invoice(env, xmlid, company, level, invoice_date=None, payment_term=None):
    """An open invoice with its receivable lines on ``level``.

    Of 20 days ago and due that day, or of ``invoice_date`` and due as ``payment_term`` says.
    """
    if env.ref(xmlid, raise_if_not_found=False):
        return
    day = invoice_date or fields.Date.context_today(env.user) - timedelta(days=20)
    journal = env["account.journal"].search([("type", "=", "sale"), ("company_id", "=", company.id)], limit=1)
    values = {
        "move_type": "out_invoice",
        "journal_id": journal.id,
        "partner_id": env.ref("base.res_partner_2").id,
        "invoice_date": day,
        "invoice_payment_term_id": payment_term.id if payment_term else False,
        "invoice_line_ids": [(0, 0, {"name": "Seguimiento", "quantity": 1, "price_unit": 100, "tax_ids": False})],
    }
    if not payment_term:
        values["invoice_date_due"] = day
    move = env["account.move"].with_company(company).create(values)
    move.action_post()
    if move.company_id != company:
        _logger.warning("%s ended up in company %s, not in %s", xmlid, move.company_id.name, company.name)
    move.line_ids.filtered(lambda line: line.account_id.account_type == "asset_receivable").followup_line_id = level
    env["ir.model.data"].create(
        {
            "module": "upgrade_prepare_demo",
            "name": xmlid.split(".")[1],
            "model": "account.move",
            "res_id": move.id,
            "noupdate": True,
        }
    )
