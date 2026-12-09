import logging
import re

from odoo.upgrade import util
from oba import add_customer_note, timed

_logger = logging.getLogger(__name__)

# A dotted name such as partner or payment.partner_id, never the tail of a longer one.
_PATH = r"(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)"

# Exact replacements, applied in this order. Each is (pattern, replacement).
_FIXES = [
    (re.compile(r"\.l10n_latam_identification_type_id\.l10n_ar_afip_code\b"), ".l10n_ar_afip_code"),
    # 19 computed l10n_ar_vat as the compact CUIT (stdnum strips ' -/'), or False if not a CUIT.
    (
        re.compile(_PATH + r"\.l10n_ar_vat\b"),
        r"(\1.l10n_ar_afip_code == '80' and (\1.vat or '').replace('-', '').replace(' ', '').replace('/', '') or False)",
    ),
    # Only the tax field was renamed: account.fiscal.position.l10n_ar_tax_type still exists in 20.
    (re.compile(r"(\bdefault_tax|\.tax_id)\.l10n_ar_tax_type\b"), r"\1.l10n_ar_withholding_tax_type"),
    # Withholdings keep a negative amount in 20; the guard keeps a second run from nesting abs().
    (re.compile(r"(?<!abs\()(?<![\w.])default_tax\.amount\b(?!\s*=[^=])"), "abs(default_tax.amount)"),
    (re.compile(r"\.l10n_ar_withholding_line_ids\b"), ".withholding_line_ids"),
    # Same currency and rate as 19: withholding_amount is in the payment currency instead.
    (re.compile(r"\.withholdings_amount\b"), ".destination_currency_withholding_amount"),
]

# What is left to report, as it reads in the formula.
_IDENTIFICATION_TYPE = re.compile(r"[\w.\])]*\.?\bl10n_latam_identification_type_id(?:\.\w+)*")
_TAX_TYPE = re.compile(r"[\w.\])]*\.l10n_ar_tax_type\b")
# The fiscal position keeps l10n_ar_tax_type in 20, so reading it from one needs no fix.
_FISCAL_POSITION = re.compile(r"position(?:_id)?\.l10n_ar_tax_type$")
_VAT = re.compile(r"[\w.\])]*\.l10n_ar_vat\b")
_PAYMENT_USE = re.compile(r"(?<![\w.])payment\.\w+")
_PAYMENT_GUARD = re.compile(
    r"\b(?:if|and|or|not)\s+payment\b(?!\s*\.)|(?<![\w.])payment\s+(?:is|and|or|if)\b|(?<![\w.])payment\s*[!=]=\s*None"
)
_COMMENT = re.compile(r"#.*$", re.MULTILINE)

_TO_REVIEW = {
    "identification": "Usá partner.l10n_ar_afip_code (80 CUIT, 86 CUIL, 96 DNI, 94 pasaporte)",
    "tax_type": "Si es del impuesto, usá l10n_ar_withholding_tax_type",
    "vat": "Usá el CUIT de vat cuando l10n_ar_afip_code == '80'",
    "payment": "Contemplá que puede llegar vacío, por ejemplo con if payment and ...",
}


def fix_formula(formula):
    """Return the formula with the exact replacements applied, and the (before, after) pairs."""
    changes = []
    for pattern, replacement in _FIXES:

        def _replace(match, replacement=replacement):
            after = match.expand(replacement)
            if (match.group(0), after) not in changes:
                changes.append((match.group(0), after))
            return after

        formula = pattern.sub(_replace, formula)
    return formula, changes


def to_review(formula):
    """Return the (data, replacement) pairs left in the formula that the script cannot fix."""
    code = _COMMENT.sub("", formula)
    found = []
    for kind, pattern in (("identification", _IDENTIFICATION_TYPE), ("tax_type", _TAX_TYPE), ("vat", _VAT)):
        for match in pattern.finditer(code):
            if kind == "tax_type" and _FISCAL_POSITION.search(match.group(0)):
                continue
            item = (match.group(0), _TO_REVIEW[kind])
            if item not in found:
                found.append(item)
    if _PAYMENT_USE.search(code) and not _PAYMENT_GUARD.search(code):
        found.append(("payment", _TO_REVIEW["payment"]))
    return found


@timed
def migrate(cr, version):
    """Fix the withholding formulas that read data renamed in 20, and report the rest.

    Feeds the customer notes of upgrade lines 2806 (what the customer has to fix) and 2807
    (what was fixed).
    """
    _logger.info("Running post-migration of l10n_ar_tax_python for version %s", version)
    if not util.column_exists(cr, "account_fiscal_position_l10n_ar_tax", "python_formula"):
        _logger.warning("account_fiscal_position_l10n_ar_tax.python_formula is missing: nothing reported")
        return

    cr.execute(
        """
        SELECT id, python_formula
          FROM account_fiscal_position_l10n_ar_tax
         WHERE webservice = 'python_formula'
           AND python_formula IS NOT NULL
         ORDER BY id
        """
    )
    rows = cr.fetchall()

    env = util.env(cr)
    lang = env.company.partner_id.lang or "es_AR"
    lines = env["account.fiscal.position.l10n_ar_tax"].with_context(lang=lang, active_test=False)
    fixed, review = [], []
    for line_id, formula in rows:
        new_formula, changes = fix_formula(formula)
        pending = to_review(new_formula)
        if not (changes or pending):
            continue
        line = lines.browse(line_id)
        names = {"posicion_fiscal": line.fiscal_position_id.name, "impuesto": line.default_tax_id.name}
        if changes:
            cr.execute(
                "UPDATE account_fiscal_position_l10n_ar_tax SET python_formula = %s WHERE id = %s",
                (new_formula, line_id),
            )
            fixed += [dict(names, antes=before, despues=after) for before, after in changes]
        review += [dict(names, dato=data, reemplazo=replacement) for data, replacement in pending]

    _logger.info("Withholding formulas: %s fixes, %s left to the customer", len(fixed), len(review))
    # Also when empty: the notes render only when the lists have something.
    add_customer_note(
        cr,
        {
            "l10n_ar_tax_python_formulas_corregidas": fixed,
            "l10n_ar_tax_python_formulas_a_revisar": review,
        },
    )
