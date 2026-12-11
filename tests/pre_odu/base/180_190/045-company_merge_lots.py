import logging

_logger = logging.getLogger(__name__)

# Company-merge case of base/19.0.0.0/end-migration.py: a lot of a shared
# product that belongs to company B. sync_shared_lot_companies must leave the
# company MOVE_TO_PARENT gave it instead of copying the (empty) company of the
# product. Checked by base/tests/expected_190.py.
# Needs the company B and the merge mapping of 035-company_merge_base.py.

MODULE = "upgrade_prepare_demo"
COMPANY_XMLID = "%s.company_merge_b" % MODULE
PRODUCT_XMLID = "%s.product_merge_lot_shared" % MODULE
LOT_XMLID = "%s.lot_merge_branch" % MODULE

# The product has no company on purpose: that is what makes the lot lose its
# own company when the merge copies the product company over it.
PRODUCT_NAME = "Upgrade Merge Shared Serial Product"
LOT_NAME = "UPG-MERGE-LOT-B"


def migrate(env):
    if "stock.lot" not in env:
        _logger.info("stock is not in this database - nothing to seed")
        return

    company = env.ref(COMPANY_XMLID, raise_if_not_found=False)
    if not company:
        _logger.info("Company B of the merge is not seeded - nothing to seed")
        return

    env["product.template"]._load_records([{
        "xml_id": PRODUCT_XMLID,
        "values": {
            "name": PRODUCT_NAME,
            "type": "consu",
            "is_storable": True,
            "tracking": "serial",
            "company_id": False,
        },
        "noupdate": True,
    }])
    product = env.ref(PRODUCT_XMLID).product_variant_id

    env["stock.lot"]._load_records([{
        "xml_id": LOT_XMLID,
        "values": {
            "name": LOT_NAME,
            "product_id": product.id,
            "company_id": company.id,
        },
        "noupdate": True,
    }])

    _logger.info(
        "Seeded the company-merge lot case: lot %s in company %s (ID: %s)",
        LOT_NAME,
        company.name,
        company.id,
    )
