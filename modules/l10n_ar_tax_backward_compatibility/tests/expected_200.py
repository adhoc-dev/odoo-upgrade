"""l10n_ar_tax_backward_compatibility 19 -> 20: the regime of the earnings withholdings of 16/17.

| 19 (l10n_ar.payment.withholding) | 20 (account.payment.withholding.line) |
| --- | --- |
| regime_code | the same, on the line l10n_ar_tax made of it (l10n_ar_payment_withholding_map_bu) |
| line with regime that l10n_ar_tax did not move | warning only, with the old ids |

modules/l10n_ar_tax_backward_compatibility/tests/test_regime_to_20.py tests the script case by case.
"""

NO_CHECK = (
    "The withholding lines are created by the migration of l10n_ar_tax, without xmlid, so no expected can point "
    "to them; the SQL test next to this file covers the script."
)
