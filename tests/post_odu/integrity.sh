#!/bin/bash
# Invariants (IntegrityCase of odoo.upgrade.testing) that live in modules/<module>/tests/.
#
#   integrity.sh prepare <db> [odoo args]   source database, before it goes to Odoo
#   integrity.sh copy <from_db> <to_db>     values the target lacks, from another database
#   integrity.sh check <db> [odoo args]     upgraded database, after our -u
#
# The odoo command comes from ODOO_BIN (default: odoo). Exit 1 when an invariant fails, and
# also when one has no value saved: Odoo skips it with an INFO line and leaves it green.
# The check ends with one "=== integrity: FAIL <file>::<invariant>: <detail> ===" line per
# failure, which is what the provider reads: the file says the module the failure belongs to.
set -o pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TABLE=upgrade_test_data
read -ra ODOO <<< "${ODOO_BIN:-odoo}"

run_tests() {
    local phase=$1 db=$2
    shift 2
    # The invariants import oba, like the scripts of the -u
    PYTHONPATH="$ROOT/lib${PYTHONPATH:+:$PYTHONPATH}" \
    "${ODOO[@]}" -d "$db" --upgrade-path="$ROOT/modules" --test-tags "integrity_case.test_$phase" \
        --stop-after-init --log-handler=odoo.upgrade.testing:INFO "$@"
}

case $1 in
prepare)
    run_tests prepare "${@:2}"
    ;;
copy)
    # Only the missing keys: a value already there was taken before the pass and wins
    psql -d "$3" -v ON_ERROR_STOP=1 -q \
        -c "CREATE TABLE IF NOT EXISTS $TABLE (key varchar(255) PRIMARY KEY, class varchar, value jsonb NOT NULL)" \
        -c "CREATE TEMP TABLE source_values (LIKE $TABLE)" \
        -c "\\copy source_values FROM PROGRAM 'psql -d $2 -Atc \"COPY $TABLE (key, class, value) TO STDOUT\"'" \
        -c "INSERT INTO $TABLE SELECT * FROM source_values ON CONFLICT (key) DO NOTHING"
    ;;
check)
    log=$(mktemp)
    trap 'rm -f "$log"' EXIT
    run_tests check "${@:2}" 2>&1 | tee "$log"
    status=$?
    python3 - "$log" <<'EOF_PY' || status=1
import re
import sys

text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
failed = False


def invariant(module, name):
    # <module>.tests.<file> is modules/<module>/tests/<file>.py
    if re.fullmatch(r"\w+\.tests\.\w+", module or ""):
        return "modules/%s.py::%s" % (module.replace(".", "/"), name)
    return "%s.%s" % (module, name) if module else name


# A failure runs from Odoo's FAIL/ERROR line, logged by the module of the test, to the next log line
for module, name, block in re.findall(
    r"(?:odoo\.upgrade\.(\w+\.tests\.\w+): )?(?:FAIL|ERROR): (\w+)\.test_check\n(.*?)(?=^\d{4}-\d{2}-\d{2} |\Z)",
    text,
    re.M | re.S,
):
    lines = [line for line in block.splitlines() if line.strip()]
    error = next((line for line in lines if re.match(r"\w[\w.]*: ", line)), "")
    # unittest appends " : <message>" to the last line of a long assertion
    tail = re.search(r" : (.+)$", lines[-1]) if len(lines) > 1 else None
    message = tail.group(1) if tail else ""
    error = error.removesuffix(" : " + message) if message else error
    print("=== integrity: FAIL %s: %s ===" % (invariant(module, name), "; ".join(filter(None, [message, error]))))
    failed = True
for key in re.findall(r"No value found for (\S+), skipping check", text):
    # The key is <module>.tests.<file>.<class>
    module, _, name = key.rpartition(".")
    print("=== integrity: FAIL %s: no value saved, nothing was compared ===" % invariant(module, name))
    failed = True
sys.exit(1 if failed else 0)
EOF_PY
    exit $status
    ;;
*)
    echo "usage: $0 prepare <db> | copy <from_db> <to_db> | check <db>" >&2
    exit 2
    ;;
esac
