"""Merge the salary rules of each concept into one rule shared by the three structures.

In 19 each concept had one rule per structure (rule_monthly_<c>, rule_sac_<c>, rule_final_<c>), all
the same but the structure. In 20 the module ships one rule per concept, rule_<c>, with the three
structures in struct_ids. Without this, loading rule_<c> next to the old rules breaks the unique
code per structure, and the old rules can't be deleted: the payslip lines point to them.

Runs before the data of the module is loaded: rule_monthly_<c> becomes rule_<c>, so the load updates
it, and every reference to the other rules of the same code (payslip lines and inputs, salary
attachments, links to the structures) moves to it. Those rules go away.
"""

import json
import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import log_message, timed

_logger = logging.getLogger(__name__)

MODULE = "l10n_ar_hr_payroll_base"
STRUCTURES = ("structure_monthly", "structure_sac", "structure_final")
OLD_PREFIXES = ("rule_monthly_", "rule_sac_", "rule_final_")
ACCOUNT_FIELDS = ("account_debit", "account_credit")


def _xmlids(cr, model, names=None):
    query = SQL("SELECT name, res_id FROM ir_model_data WHERE module = %s AND model = %s", MODULE, model)
    if names:
        query = SQL("%s AND name IN %s", query, tuple(names))
    cr.execute(query)
    return dict(cr.fetchall())


def _target_rules(cr):
    """``{code: rule id}``, renaming rule_monthly_<c> to rule_<c> unless rule_<c> is already there."""
    rules = _xmlids(cr, "hr.salary.rule")
    if not rules:
        return {}, {}
    cr.execute(SQL("SELECT id, code FROM hr_salary_rule WHERE id IN %s", tuple(rules.values())))
    code_of = dict(cr.fetchall())
    targets = {code_of[rid]: rid for name, rid in rules.items() if not name.startswith(OLD_PREFIXES)}
    for name, rid in rules.items():
        if name.startswith("rule_monthly_") and code_of[rid] not in targets:
            util.rename_xmlid(cr, f"{MODULE}.{name}", f"{MODULE}.rule_{name[len('rule_monthly_') :]}")
            targets[code_of[rid]] = rid
    copies = {rid: code_of[rid] for name, rid in rules.items() if name.startswith(OLD_PREFIXES)}
    return targets, copies


def _merge_values(cr, target, sources):
    """Keep on ``target`` the accounts and LSD codes it lacks, taken from ``sources``.

    The accounts are company dependent (a jsonb by company): the target keeps its own and takes the
    companies it has no account for. A company with another account on a source is reported.
    """
    lsd_fields = [
        f for f in ("l10n_ar_lsd_code", "l10n_ar_lsd_code_second_half") if util.column_exists(cr, "hr_salary_rule", f)
    ]
    fields = [*ACCOUNT_FIELDS, *lsd_fields]
    cr.execute(
        SQL(
            "SELECT id, code, %s FROM hr_salary_rule WHERE id IN %s",
            SQL(", ").join(SQL.identifier(f) for f in fields),
            (target, *sources),
        )
    )
    rows = {row[0]: dict(zip(["code", *fields], row[1:])) for row in cr.fetchall()}
    merged = rows[target]
    for source in sources:
        for field in ACCOUNT_FIELDS:
            own, other = merged[field] or {}, rows[source][field] or {}
            for company in own.keys() & other.keys():
                if own[company] != other[company]:
                    log_message(
                        cr,
                        f"Payroll rule {merged['code']}: company {company} had another {field} in another "
                        "structure. The merged rule keeps the one of the monthly structure: check it.",
                        "warning",
                        module=MODULE,
                    )
            merged[field] = {**other, **own}
        for field in lsd_fields:
            merged[field] = merged[field] or rows[source][field]
    cr.execute(
        SQL(
            "UPDATE hr_salary_rule SET %s WHERE id = %s",
            SQL(", ").join(
                SQL("%s = %s::jsonb", SQL.identifier(f), json.dumps(merged[f]))
                if f in ACCOUNT_FIELDS
                else SQL("%s = %s", SQL.identifier(f), merged[f])
                for f in fields
            ),
            target,
        )
    )


@timed
def migrate(cr, version):
    structures = list(_xmlids(cr, "hr.payroll.structure", STRUCTURES).values())
    targets, copies = _target_rules(cr)
    if not targets:
        _logger.info("No payroll rule of %s: nothing to merge", MODULE)
        return
    sources = {}
    for rid, code in copies.items():
        if rid not in targets.values() and code in targets:
            sources.setdefault(code, set()).add(rid)
    # Other rules with the code of a concept in these structures: whatever the pass of Odoo made
    # with that code out of the payslip input types.
    if structures:
        cr.execute(
            SQL(
                """
                SELECT r.id, r.code
                  FROM hr_salary_rule r
                  JOIN hr_payroll_structure_hr_salary_rule_rel rel ON rel.hr_salary_rule_id = r.id
                 WHERE rel.hr_payroll_structure_id IN %s
                   AND r.code IN %s
                   AND r.id NOT IN %s
                """,
                tuple(structures),
                tuple(targets),
                tuple(targets.values()),
            )
        )
        for rid, code in cr.fetchall():
            sources.setdefault(code, set()).add(rid)
    mapping = {}
    for code, rule_ids in sources.items():
        _merge_values(cr, targets[code], sorted(rule_ids))
        mapping.update(dict.fromkeys(rule_ids, targets[code]))
    if not mapping:
        _logger.info("The payroll rules are already one per concept")
        return
    # replace_xmlid=False: the xmlids of the old rules must not point to the merged rule, or the end
    # of the -u would delete it as data the module no longer loads.
    util.replace_record_references_batch(cr, mapping, "hr.salary.rule", replace_xmlid=False)
    util.remove_records(cr, "hr.salary.rule", list(mapping))
    _logger.info("Merged %s payroll rules into %s rules shared by the structures", len(mapping), len(targets))
