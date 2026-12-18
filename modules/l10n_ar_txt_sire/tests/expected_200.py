# l10n_ar_txt_sire 18 -> 20 (tarea 78163).
#
# El script completa sire_person_type de los contactos del exterior con el is_company que el
# pre-odoo respalda antes del pase. Un check declarativo pediria sembrar esos contactos en la base
# canonica con el modulo instalado en 18, que es la unica version donde fue instalable.
#
# Las ramas del script (los dos valores, el contacto que ya lo tiene cargado, el que esta fuera del
# respaldo, el respaldo que no esta y la segunda corrida) las cubre
# modules/l10n_ar_txt_sire/tests/test_person_type_to_20.py, que crea su propia base de Postgres y
# corre en segundos.
NO_CHECK = (
    "El dato de origen esta en la base vieja, no en la nueva: el check corre despues del -u y no "
    "puede ver con que is_company llego cada contacto. Verificarlo pediria sembrar contactos del "
    "exterior en la base canonica con l10n_ar_txt_sire instalado en 18, la unica version donde fue "
    "instalable; la unica base productiva con el modulo es ospsa (saas.database.module_ids, "
    "18/12/2026). Las ramas del script las cubre test_person_type_to_20.py, contra una base de "
    "Postgres propia."
)
