import logging

_logger = logging.getLogger(__name__)

# Company-merge case of base/19.0.0.0/end-migration.py: the same serial held by
# two companies, which is what v18 allowed and v19 does not. merge_duplicate_lots
# has to leave one lot and repoint the other one at it. Checked by
# base/tests/expected_190.py.
# Needs the company B and the merge mapping of 035-company_merge_base.py.

MODULE = "upgrade_prepare_demo"
COMPANY_XMLID = "%s.company_merge_b" % MODULE
PRODUCT_XMLID = "%s.product_merge_lot_shared" % MODULE
KEEP_XMLID = "%s.lot_merge_keep" % MODULE
DUP_XMLID = "%s.lot_merge_dup" % MODULE

# The product has no company on purpose: that is what makes v19 want a single
# lot for this serial, shared by both companies.
PRODUCT_NAME = "Upgrade Merge Shared Serial Product"
LOT_NAME = "UPG-MERGE-SERIAL"

# The internal reference tells the two lots apart, and it is what the check
# reads to know which one survived the merge.
KEEP_REF = "A-SIDE"
DUP_REF = "B-SIDE"


def migrate(env):
    if "stock.lot" not in env:
        _logger.info("stock is not in this database - nothing to seed")
        return

    company = env.ref(COMPANY_XMLID, raise_if_not_found=False)
    if not company:
        _logger.info("Company B of the merge is not seeded - nothing to seed")
        return
    main_company = env.ref("base.main_company")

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

    # The one in the main company is loaded first so it is the oldest of the
    # two: with no stock on either side, that is the one the merge keeps.
    env["stock.lot"]._load_records([{
        "xml_id": KEEP_XMLID,
        "values": {
            "name": LOT_NAME,
            "ref": KEEP_REF,
            "product_id": product.id,
            "company_id": main_company.id,
        },
        "noupdate": True,
    }])
    env["stock.lot"]._load_records([{
        "xml_id": DUP_XMLID,
        "values": {
            "name": LOT_NAME,
            "ref": DUP_REF,
            "product_id": product.id,
            "company_id": company.id,
        },
        "noupdate": True,
    }])

    _logger.info(
        "Seeded the company-merge lot case: serial %s in %s and in %s (ID: %s)",
        LOT_NAME,
        main_company.name,
        company.name,
        company.id,
    )
