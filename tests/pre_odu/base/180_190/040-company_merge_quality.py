import logging

_logger = logging.getLogger(__name__)

# Caso de la migracion COMPANY MERGE de base/19.0.0.0: dos companies A y B en
# 18, y en 19 B pasa a ser branch de A. end-migration.py mueve a la parent
# (MOVE_TO_PARENT) el company_id de lo operativo, incluidos los puntos de
# control y los equipos de calidad. Los verifica base/tests/expected_190.py.
# Usa la company B y el mapeo de 035-company_merge_base.py.

NAME = "Sucursal Fusion Declarativa"
COMPANY_XMLID = "upgrade_prepare_demo.company_merge_b"
LOCATION_XMLID = "upgrade_prepare_demo.location_company_merge"
PICKING_TYPE_XMLID = "upgrade_prepare_demo.picking_type_company_merge"
TEAM_XMLID = "upgrade_prepare_demo.quality_team_company_merge"
POINT_XMLID = "upgrade_prepare_demo.quality_point_company_merge"


def migrate(env):
    if "quality.point" not in env or "stock.picking.type" not in env:
        _logger.info("quality is not in this database - not seeding the company-merge case")
        return

    company = env.ref(COMPANY_XMLID, raise_if_not_found=False)
    if not company:
        _logger.info("Company B of the merge is not seeded - nothing to seed")
        return

    # 1. Una recepcion de B: el punto de control necesita un tipo de operacion
    #    de la misma company (check_company). Sin almacen, porque uno nuevo trae
    #    reglas de subcontratacion de B y, al fusionar, A queda con reglas hacia
    #    dos ubicaciones (warning SUBCONTRACT REALIGN).
    env["stock.location"].with_company(company)._load_records([{
        "xml_id": LOCATION_XMLID,
        "values": {
            "name": NAME,
            "usage": "internal",
            "location_id": env.ref("stock.stock_location_locations").id,
            "company_id": company.id,
        },
        "noupdate": True,
    }])
    location = env.ref(LOCATION_XMLID)
    env["stock.picking.type"].with_company(company)._load_records([{
        "xml_id": PICKING_TYPE_XMLID,
        "values": {
            "name": NAME,
            "code": "incoming",
            "sequence_code": "UPCMB",
            "company_id": company.id,
            # Dadas, para que los computes no busquen un almacen de B
            "default_location_src_id": env.ref("stock.stock_location_suppliers").id,
            "default_location_dest_id": location.id,
        },
        "noupdate": True,
    }])
    picking_type = env.ref(PICKING_TYPE_XMLID)

    # 2. Lo de calidad de B: un equipo y un punto de control sobre la recepcion
    #    de B. Si el punto queda en la branch, confirmar una compra
    #    en la parent da error de companies.
    env["quality.alert.team"].with_company(company)._load_records([{
        "xml_id": TEAM_XMLID,
        "values": {"name": "Upgrade Company Merge Team", "company_id": company.id},
        "noupdate": True,
    }])
    team = env.ref(TEAM_XMLID)
    env["quality.point"].with_company(company)._load_records([{
        "xml_id": POINT_XMLID,
        "values": {
            "title": "Upgrade Company Merge Point",
            "company_id": company.id,
            "team_id": team.id,
            "picking_type_ids": [(6, 0, picking_type.ids)],
        },
        "noupdate": True,
    }])

    _logger.info("Seeded the quality records of company %s (ID: %s)", company.name, company.id)
