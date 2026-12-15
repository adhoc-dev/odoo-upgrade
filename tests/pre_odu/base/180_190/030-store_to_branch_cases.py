import logging

_logger = logging.getLogger(__name__)

# Casos de la migracion STORE TO BRANCH de base/19.0.0.0 (pre-migration.py
# respalda res_store y los store_id; end-migration.py resuelve cada store a una
# company y reescribe los company_id de los registros que lo referenciaban).
# Los verifica base/tests/expected_190.py.
#
# POR QUE HAY QUE SEMBRAR (la base canonica NO alcanza como ancla):
# la base ya trae stores (Rosario, Buenos Aires, Unidad A/B) y registros que los
# referencian, pero ni los stores ni ninguna de las companies destino tienen
# xmlid — las branches las CREA la migracion, y un registro creado por la
# migracion no se puede referenciar (ADR 0007: el check resuelve los ref contra
# ir_model_data). La unica forma de tener una company destino referenciable es
# que exista ANTES con su xmlid: get_store_to_company_mapping resuelve cada
# store primero por company homonima ya existente y recien despues crea una
# branch nueva. Esta siembra entra por ese camino.
#
# _load_records (nativo de BaseModel) registra los xmlids estables en
# ir.model.data bajo el modulo virtual 'upgrade_prepare_demo' (mismo mecanismo
# que '__export__': ningun addon lo carga, asi que _process_end nunca los
# reapea) y es idempotente: re-correr el script no duplica registros.

NAME = "Sucursal Declarativa"
COMPANY_XMLID = "upgrade_prepare_demo.company_store_to_branch"
STORE_XMLID = "upgrade_prepare_demo.store_to_branch"


def migrate(env):
    if "res.store" not in env:
        _logger.info("multi_store is not in this database - nothing to seed")
        return
    Journal = env["account.journal"]
    if "store_id" not in Journal._fields:
        _logger.info("account_multi_store is not in this database - nothing to seed")
        return

    # El store sembrado tiene que colgar de un store que YA sea padre de otro
    # (ver el paso 2). Si ninguno lo es, no hay de donde colgarlo y crearlo
    # suelto lo convertiria en un store RAIZ de mas, que le mueve la parent
    # company detectada a TODOS los casos de la base. Sin ese ancla el caso no
    # aplica: no se siembra nada y el check post -u lo dice como ref ausente,
    # que es el diagnostico correcto. El gate va aca arriba, antes de crear la
    # company: sembrar a medias daria un mismatch de parent_id que se lee como
    # culpa del migration script.
    Store = env["res.store"]
    parent_store = Store.search([("parent_id", "!=", False)], order="id", limit=1).parent_id
    if not parent_store:
        _logger.info(
            "No store has a parent in this database - not seeding the "
            "store-to-branch case (it would add a second root store)"
        )
        return

    main_company = env.ref("base.main_company")

    # 1. La company destino, con xmlid. end-migration la encuentra por nombre
    #    (Company.search([("name", "=", store_name)])) y la cuelga de la parent
    #    en vez de crear una branch nueva. Se crea SIN parent_id, igual que las
    #    que crea la migracion, y sin plan de cuentas: asi es como nacen todas
    #    las branches de este script (copy_parent_account_defaults_to_branches
    #    es justamente la contraparte de eso).
    env["res.company"]._load_records([{
        "xml_id": COMPANY_XMLID,
        "values": {"name": NAME, "currency_id": main_company.currency_id.id},
        "noupdate": True,
    }])
    company = env.ref(COMPANY_XMLID)

    # 2. El store homonimo. Cuelga de un store que YA es padre de otro, a
    #    proposito: get_store_to_company_mapping toma como store raiz el primero
    #    sin parent_id, y de ese store sale la company parent de TODA la
    #    corrida. Un store raiz de mas se la moveria a todos los demas casos de
    #    la base. Colgarlo de un padre que ya existe no agrega un store raiz ni
    #    cambia el que ya habia. Si no hubiera ninguno, el gate de arriba corto.
    Store._load_records([{
        "xml_id": STORE_XMLID,
        "values": {
            "name": NAME,
            "company_id": main_company.id,
            "parent_id": parent_store.id,
        },
        "noupdate": True,
    }])
    store = env.ref(STORE_XMLID)

    # 3. Los dos diarios del caso. account.journal es uno de los tres modelos
    #    con store_id PROPIO (no related) — los related los saltea
    #    migrate_store_fields_to_company a proposito —, y es el que mas duele si
    #    se mueve mal. Los codes son de 5 chars y no chocan con ninguno de la
    #    base, para no meter a estos dos en _resolve_journal_code_collisions.
    Journal._load_records([{
        # Rama principal: store -> company homonima.
        "xml_id": "upgrade_prepare_demo.journal_store_to_branch",
        "values": {
            "name": "Upgrade Store To Branch",
            "code": "UPSTB",
            "type": "general",
            "company_id": main_company.id,
            "store_id": store.id,
        },
        "noupdate": True,
    }, {
        # Rama de preservacion: sin store, se queda donde esta.
        "xml_id": "upgrade_prepare_demo.journal_no_store",
        "values": {
            "name": "Upgrade No Store",
            "code": "UPNST",
            "type": "general",
            "company_id": main_company.id,
        },
        "noupdate": True,
    }])

    # 4. Tipo de compra con el diario del store. purchase.order.type no tiene
    #    store_id propio: queda en la main company, y su invoice_company_id (que
    #    purchase_order_type_ux agrega en 19 y completa con la company del
    #    diario durante el -u) apunta a la main. Cuando STORE TO BRANCH mueve el
    #    diario a la sucursal, el tipo tiene que seguirlo en invoice_company_id
    #    (T-126734). Si no existe purchase_order_type, no aplica.
    if "purchase.order.type" in env and "journal_id" in env["purchase.order.type"]._fields:
        env["purchase.order.type"]._load_records([{
            "xml_id": "upgrade_prepare_demo.purchase_type_store_to_branch",
            "values": {
                "name": "Upgrade Store To Branch",
                "company_id": main_company.id,
                "journal_id": env.ref("upgrade_prepare_demo.journal_store_to_branch").id,
            },
            "noupdate": True,
        }])

    _logger.info(
        "Seeded the store-to-branch case: store %s (ID: %s) -> company %s (ID: %s)",
        NAME, store.id, company.name, company.id,
    )
