import logging

_logger = logging.getLogger(__name__)

# Branches that already exist in 18, so neither the company merge nor the store
# to branch of base/19.0.0.0/end-migration.py turns them into branches. Their
# own tree, under a root company of its own: base.main_company is the anchor of
# the merge and store cases, and its VAT is not known here.
#
#   Upgrade Entidad Padre      (CUIT 30714295698, no ARBA CIT)
#   ├── Upgrade Sucursal Mismo CUIT   (same CUIT, CIT "CIT-SUCURSAL")
#   ├── Upgrade Sucursal Otro CUIT    (CUIT 30710000006, CIT "CIT-OTRA-ENTIDAD")
#   └── Upgrade Sucursal Auxiliar     (no CUIT, never invoiced)
#
# Checked by modules/base/tests/expected_190.py (fill_pre_existing_branch_vat:
# the auxiliary branch keeps no VAT) and modules/l10n_ar_ux/tests/expected_190.py
# (l10n_ar_ux/19.0.1.0.0/end-migration.py: the parent takes the CIT of the
# branch with its CUIT, not the other one). The branch that invoiced and gets
# the VAT is not seeded, it needs an ARCA certificate: it is covered by
# tests/base/test_pre_existing_branch_vat.py.

PREFIX = "upgrade_prepare_demo.company_pre_existing_"
PARENT_VAT = "30714295698"
OTHER_VAT = "30710000006"


def migrate(env):
    if "l10n_latam_identification_type_id" not in env["res.partner"]._fields:
        _logger.info("l10n_latam_base is not in this database - nothing to seed")
        return
    ar = env.ref("base.ar")
    cuit = env.ref("l10n_ar.it_cuit", raise_if_not_found=False)
    currency = env.ref("base.main_company").currency_id
    with_cit = "arba_cit" in env["res.company"]._fields

    def load(suffix, name, vat=False, parent=None, cit=False):
        values = {"name": name, "currency_id": currency.id, "country_id": ar.id}
        if parent:
            values["parent_id"] = parent.id
        if with_cit:
            values["arba_cit"] = cit
        env["res.company"]._load_records([{
            "xml_id": PREFIX + suffix,
            "values": values,
            "noupdate": True,
        }])
        company = env.ref(PREFIX + suffix)
        # The VAT goes on the partner with its identification type, like a
        # company loaded by hand: the company field is only a related.
        company.partner_id.write({
            "vat": vat,
            "l10n_latam_identification_type_id": vat and cuit and cuit.id,
        })
        return company

    parent = load("parent", "Upgrade Entidad Padre", PARENT_VAT)
    load("same_vat", "Upgrade Sucursal Mismo CUIT", PARENT_VAT, parent, "CIT-SUCURSAL")
    load("other_vat", "Upgrade Sucursal Otro CUIT", OTHER_VAT, parent, "CIT-OTRA-ENTIDAD")
    load("auxiliary", "Upgrade Sucursal Auxiliar", parent=parent)
    _logger.info("Seeded the pre-existing branches under %s", parent.name)
