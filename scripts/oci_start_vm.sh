#!/usr/bin/env bash
# Start the stopped collector VM "tc-collector", retrying while Oracle refuses ("Too many requests
# for the tenant", HTTP 429, or no capacity). Run it from Oracle Cloud Shell (Marseille region):
#   curl -fsSL https://raw.githubusercontent.com/MerabtiAmar/train-et-correspondances/main/scripts/oci_start_vm.sh | bash
# Only ever sends START to tc-collector: never stops, reboots or touches any other instance
# (the family VM siwel-turn is off-limits). Stops as soon as the VM runs. Safe to re-run.
# Tunables: TRIES (default 40) and WAIT seconds between tries (default 180), i.e. 2 hours.
set -uo pipefail

NAME=tc-collector
TRIES=${TRIES:-40}
WAIT=${WAIT:-180}
ERR=$(mktemp)
trap 'rm -f "$ERR"' EXIT

now() { date +%H:%M; }
command -v oci >/dev/null || {
  echo "outil « oci » absent : lancez ce script dans Oracle Cloud Shell." >&2
  exit 1
}

id=$(oci search resource structured-search \
  --query-text "query instance resources where displayName = '$NAME' && lifecycleState != 'TERMINATED'" \
  --query 'data.items[0].identifier' --raw-output 2>"$ERR" || true)
if [ -z "$id" ] || [ "$id" = "null" ]; then
  echo "instance $NAME introuvable dans la région ${OCI_REGION:-courante} : ouvrez Cloud Shell dans la région Marseille." >&2
  sed 's/^/  /' "$ERR" >&2
  exit 1
fi
echo "$(now) $NAME trouvée (…${id: -12}). Un essai toutes les $((WAIT / 60)) min, $TRIES essais au plus."

for i in $(seq 1 "$TRIES"); do
  state=$(oci compute instance get --instance-id "$id" \
    --query 'data."lifecycle-state"' --raw-output 2>"$ERR" || echo "inconnu")
  case "$state" in
    RUNNING)
      echo "$(now) OK : $NAME tourne. Le collecteur redémarre tout seul."
      exit 0
      ;;
    STOPPED)
      if oci compute instance action --instance-id "$id" --action START >/dev/null 2>"$ERR"; then
        echo "$(now) essai $i : démarrage accepté, la VM démarre…"
        WAIT_NOW=60
      else
        msg=$(grep -o '"message": "[^"]*"' "$ERR" | head -n 1)
        echo "$(now) essai $i : refusé par Oracle ${msg:-(voir ci-dessous)}"
        [ -n "$msg" ] || sed 's/^/  /' "$ERR" | head -n 5
        WAIT_NOW=$WAIT
      fi
      ;;
    *)
      echo "$(now) essai $i : état $state, on attend."
      WAIT_NOW=60
      ;;
  esac
  sleep "$WAIT_NOW"
done
echo "$(now) toujours pas démarrée après $TRIES essais : relancez la même commande plus tard."
exit 1
