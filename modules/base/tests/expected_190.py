# Test declarativo de la migracion STORE TO BRANCH de base/19.0.0.0, y al
# final los casos de COMPANY MERGE (dos companies A y B; B pasa a branch de A
# y lo operativo de B se mueve a A).
#
# La transformacion: en 18 una sola company con varios res.store; en 19 los
# stores no existen mas y cada uno pasa a ser una branch (res.company colgada de
# la parent). end-migration.py resuelve store -> company
# (get_store_to_company_mapping) y despues reescribe el company_id de todo lo
# que tenia store_id (migrate_store_fields_to_company).
#
#   store con company homonima ya existente  -> los registros de ese store van
#                                               a ESA company
#   store sin company homonima               -> se crea una branch nueva
#   registro sin store                       -> no se toca (preservacion)
#
# QUE NO CUBRE ESTE ARCHIVO, y por que. La rama mas comun en produccion —el
# store que NO matchea ninguna company y termina en una branch que la migracion
# CREA— queda fuera del carril declarativo: esa company nace sin xmlid y el
# check resuelve los ref contra ir_model_data, asi que no hay forma de
# apuntarle. Por eso el caso positivo de aca entra por la otra rama, la de
# company homonima preexistente, que es la unica cuyo destino se puede
# referenciar (la siembra la crea con xmlid en
# tests/pre_odu/base/180_190/030-store_to_branch_cases.py).
#
# DE QUE DEPENDE EL ROJO, que es lo que este carril no puede declarar. El
# assert de res.company ejercita la deteccion de la parent company por su
# camino de FALLBACK: la primera query de get_store_to_company_mapping
# (sale_order + stock_warehouse) no resuelve en la base canonica, y recien por
# eso la parent sale de la company del store raiz. Si esa base llegara a tener
# sale orders con warehouse en una sola company raiz, esa primera query pasa a
# devolver una fila, el fallback deja de correr y los seis asserts de aca
# siguen en VERDE sin haber tocado el codigo que verifican. El verde prueba el
# resultado, no el camino: al tocar la data canonica hay que rehacer el rojo
# (revertir el fix y ver el fail) para saber que el assert sigue discriminando.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007): la base que
# recibimos se da por buena.

EXPECTED = {
    "account.account": {
        # Company-merge case (040-company_merge_accounts.py): two accounts with
        # the same code, name, type and currency, one reconcilable in the branch
        # and one not in the main company. They must NOT be merged: a merge would
        # leave one account whose reconcile may be wrong, so both refs still
        # resolve. The main one keeps the code and the reconcile it had.
        ref("upgrade_prepare_demo.account_merge_main_not_reconcile"): {
            "code": "2.1.9.99.001",
            "reconcile": False,
        },
        # The branch one is renumbered with the marker after the one-digit header
        # segments (2.1.9), so it stays in the 2.1 group instead of jumping to
        # 2.2, and it keeps reconcile = True.
        ref("upgrade_prepare_demo.account_merge_branch_reconcile"): {
            "code": "2.1.9.2.99.001",
            "reconcile": True,
        },
        # Two income accounts with the same code and the same es_AR name, but a
        # different en_US name: they must be merged, because the name is
        # compared in every installed language. The merge moves the xmlid of the
        # removed account to the kept one, so both refs end in one account with
        # both companies. Only the main one was monetary, and an income account
        # never is, so the merged one is not.
        ref("upgrade_prepare_demo.account_merge_main_income"): {
            "code": "99991001",
            "company_ids": [ref("base.main_company"), ref("upgrade_prepare_demo.company_merge_b")],
            "is_monetary": False,
        },
        ref("upgrade_prepare_demo.account_merge_branch_income"): {
            "code": "99991001",
            "company_ids": [ref("base.main_company"), ref("upgrade_prepare_demo.company_merge_b")],
            "is_monetary": False,
        },
        # Two expense accounts with the same en_US name but a different name in
        # the installed language: they must be merged, because en_US is always
        # compared too.
        ref("upgrade_prepare_demo.account_merge_main_translated"): {
            "code": "99991003",
            "company_ids": [ref("base.main_company"), ref("upgrade_prepare_demo.company_merge_b")],
        },
        ref("upgrade_prepare_demo.account_merge_branch_translated"): {
            "code": "99991003",
            "company_ids": [ref("base.main_company"), ref("upgrade_prepare_demo.company_merge_b")],
        },
        # Cash accounts are never merged. The code has no dots, so the branch
        # one gets a suffix and not a copy of the code (99991002.99991002).
        ref("upgrade_prepare_demo.account_merge_main_cash"): {
            "code": "99991002",
        },
        ref("upgrade_prepare_demo.account_merge_branch_cash"): {
            "code": "99991002.1",
        },
    },
    "account.journal": {
        # Rama "store -> company homonima": parte de company_id = Muebleria US
        # (la main company) y store_id = el store sembrado "Sucursal
        # Declarativa". migrate_store_fields_to_company tiene que dejarlo en la
        # company del mismo nombre. Si queda en la main company, el UPDATE por
        # store no corrio (store_mapping vacio, o el modelo quedo afuera del
        # barrido de ir.model.fields); si queda en cualquier otra, el store se
        # resolvio a la company equivocada, que es el bug que mas caro sale:
        # los diarios de una sucursal facturando desde otra.
        ref("upgrade_prepare_demo.journal_store_to_branch"): {
            "company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
        },
        # Rama de preservacion: mismo modelo, misma company de partida, pero
        # sin store. Tiene que quedarse en la main company. Verifica que el
        # UPDATE filtre por store_id y no arrastre a toda la tabla — el falso
        # positivo mas probable de una migracion que mueve company_id por SQL.
        ref("upgrade_prepare_demo.journal_no_store"): {
            "company_id": ref("base.main_company"),
        },
    },
    "purchase.order.type": {
        # Rama "tipo de compra con el diario de un store": el diario se va a la
        # sucursal, pero el tipo no tiene store_id propio y se queda en la main
        # company. purchase_order_type_ux le fija invoice_company_id a la
        # company del diario durante el -u (la main, que es donde el diario
        # todavia esta), asi que sin align_order_type_invoice_company el tipo
        # factura con la parent contra un diario de la sucursal y Odoo corta
        # por companies inconsistentes (T-126734). Si invoice_company_id queda
        # en la main company, la alineacion no recorrio purchase_order_type; si
        # el diario aparece vacio, la limpieza lo borro por error.
        ref("upgrade_prepare_demo.purchase_type_store_to_branch"): {
            "invoice_company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
            "journal_id": ref("upgrade_prepare_demo.journal_store_to_branch"),
        },
    },
    "stock.warehouse": {
        # Preservacion en el otro modelo con store_id propio: el almacen de la
        # main company nunca tuvo store, asi que se queda donde esta. En la base
        # canonica conviven con el dos almacenes que SI tienen store (Rosario y
        # Bs As) y que se van a sus branches; esto verifica que ese movimiento
        # no se lleve puesto al que no corresponde.
        ref("stock.warehouse0"): {
            "company_id": ref("base.main_company"),
        },
    },
    "stock.location": {
        # Preservacion de migrate_warehouse_stock_to_company: esa funcion
        # realinea TODO el subarbol de ubicaciones de cada almacen con la
        # company del almacen, por SQL y sin filtrar por store. WH/Stock cuelga
        # del almacen de la main company, que no migra, asi que tiene que
        # seguir ahi. Si aparece en otra company, el realineo agarro el arbol
        # equivocado y se llevo el stock de la parent a una sucursal.
        ref("stock.stock_location_stock"): {
            "company_id": ref("base.main_company"),
        },
    },
    "stock.rule": {
        # Rama "regla del almacen con store": nace en la main company con el
        # almacen sembrado (032-store_to_branch_warehouse_rules.py), y el
        # almacen se va a la company del store. La regla lo tiene que seguir.
        # Si queda en la main company, confirmar un pedido de ese almacen crea
        # movimientos en la parent hacia ubicaciones de la branch y Odoo corta
        # con "inconsistencias en la empresa".
        ref("upgrade_prepare_demo.rule_store_to_branch"): {
            "company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
        },
        # La regla de la ruta cross-dock del mismo almacen. La ruta esta
        # archivada y no tiene almacenes: solo la regla la ata al almacen. Si
        # queda en la main company, la ruta no se reconocio como del almacen y
        # se quedo en la parent con sus reglas.
        ref("upgrade_prepare_demo.rule_crossdock_store_to_branch"): {
            "company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
        },
        # Preservacion: la regla de entrega del almacen de la main company,
        # que no migra. Si cambia, el UPDATE no filtro por warehouse_id.
        ref("upgrade_prepare_demo.rule_main_warehouse"): {
            "company_id": ref("base.main_company"),
        },
    },
    "stock.route": {
        # La ruta de entrega del mismo almacen, que solo sirve a ese almacen.
        # Odoo exige que la regla y su ruta tengan la misma company: si la
        # ruta queda en la main company con la regla en la branch, cualquier
        # cambio sobre la regla o la ruta corta con un error de validacion.
        ref("upgrade_prepare_demo.route_store_to_branch"): {
            "company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
        },
    },
    "sale.order.type": {
        # El tipo de venta con el almacen sembrado. Una orden solo ofrece los
        # tipos y almacenes de su company: si el tipo queda en la main company,
        # la orden tambien, el almacen de la branch no se puede elegir y la
        # mercaderia sale de un almacen de la parent. Si el almacen aparece
        # vacio, el tipo no se movio y la migracion se lo limpio.
        ref("upgrade_prepare_demo.sale_type_store_to_branch"): {
            "company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
            "warehouse_id": ref("upgrade_prepare_demo.warehouse_store_to_branch"),
        },
        # Preservacion: el tipo con el almacen de la main company no se mueve.
        ref("upgrade_prepare_demo.sale_type_main_warehouse"): {
            "company_id": ref("base.main_company"),
            "warehouse_id": ref("stock.warehouse0"),
        },
    },
    "stock.warehouse.orderpoint": {
        # Misma rama para el reabastecimiento: parte en la main company sobre
        # el almacen sembrado. Si queda ahi, la regla de reabastecimiento
        # apunta a un almacen y una ubicacion de otra company y no se puede
        # editar ni correr.
        ref("upgrade_prepare_demo.orderpoint_store_to_branch"): {
            "company_id": ref("upgrade_prepare_demo.company_store_to_branch"),
        },
    },
    "res.company": {
        # La rama que ARMA la jerarquia, que es el punto de toda la migracion:
        # no alcanza con que los registros del store cambien de company, la
        # company tiene que quedar colgada de la parent. La parent sale del
        # store raiz ("Your Company Stores", company_id = la main company), asi
        # que la sucursal del store sembrado tiene que terminar como branch de
        # base.main_company. Si aparece vacio, el store matcheo la company por
        # nombre pero nadie le seteo el parent_id y quedo como una company
        # independiente mas; si aparece OTRA company, la deteccion de la parent
        # eligio mal la raiz del arbol, y ahi se va todo lo que cuelga de la
        # raiz: cierre fiscal, talonarios y el shared_to_branches de los
        # diarios.
        ref("upgrade_prepare_demo.company_store_to_branch"): {
            "parent_id": ref("base.main_company"),
        },
        # Preservacion del otro lado: la parent es la raiz del arbol y tiene
        # que seguir siendolo. El matcheo store -> company es POR NOMBRE y
        # cuelga de la parent todo lo que matchea; si alguna vez matcheara la
        # propia parent, esto lo muestra antes que cualquier sintoma funcional
        # (una raiz convertida en branch pierde su cierre fiscal).
        ref("base.main_company"): {
            "parent_id": None,
        },
        # COMPANY MERGE, rama que arma la jerarquia: la company sembrada en
        # tests/pre_odu/base/180_190/035-company_merge_base.py parte sin
        # parent y el mapeo de migration_19_end_multicompany la declara B de la
        # main. Si queda vacio, el modo company merge no corrio (el mapeo no
        # llego o no se leyo) y los demas casos de esta rama no prueban nada.
        ref("upgrade_prepare_demo.company_merge_b"): {
            "parent_id": ref("base.main_company"),
        },
    },
    "quality.point": {
        # COMPANY MERGE, rama MOVE_TO_PARENT: el punto de control parte en la
        # company B. Si queda en B, quality.point quedo afuera de MODEL_STRATEGY
        # y confirmar una compra en la parent falla por companies incompatibles
        # al crear el control de calidad.
        ref("upgrade_prepare_demo.quality_point_company_merge"): {
            "company_id": ref("base.main_company"),
        },
    },
    "quality.alert.team": {
        # COMPANY MERGE, rama MOVE_TO_PARENT: el equipo parte en la company B.
        # Si queda en B, el punto de control movido a la parent apunta a un
        # equipo de otra company y el check_company de team_id lo rechaza.
        ref("upgrade_prepare_demo.quality_team_company_merge"): {
            "company_id": ref("base.main_company"),
        },
    },
    "res.partner": {
        # De base/0.0.0/end-230-fill_partner_country.py, sembrado por
        # tests/pre_odu/base/always/020-partners_without_country.py.
        # Consumidor final sin pais ni provincia: tiene que quedar en Argentina.
        # Si sigue vacio, Odoo no le aplica ninguna posicion fiscal y la factura
        # sale sin IVA.
        ref("upgrade_prepare_demo.partner_no_country_cf"): {
            "country_id": ref("base.ar"),
        },
        # Cliente del exterior: el script no puede saber su pais y no lo toca.
        # Si viene Argentina, se le cambio la posicion fiscal a un extranjero.
        ref("upgrade_prepare_demo.partner_no_country_ext"): {
            "country_id": None,
        },
        # Sin tipo de responsabilidad: el pais no le cambia nada y no se toca.
        ref("upgrade_prepare_demo.partner_no_country_no_resp"): {
            "country_id": None,
        },
        # Con provincia: end-230 no lo toca (filtra state_id IS NULL), pero en el
        # salto a 19 la actualizacion de Odoo ya le completa el pais desde la
        # provincia. Si viene vacio, ese paso de Odoo dejo de hacerlo y el contacto
        # se queda sin posicion fiscal.
        ref("upgrade_prepare_demo.partner_no_country_with_state"): {
            "country_id": ref("base.ar"),
        },
    },
}
