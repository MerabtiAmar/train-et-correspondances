#!/usr/bin/env bash
# STOPGAP (2026-12-19): run the normal collector on a GitHub Actions runner while the Oracle VM
# tc-collector cannot start ("Out of host capacity"). Remove it with its workflow once the VM
# collects again (docs/decisions/0021-stopgap-collector.md).
# data/ is saved as an asset of the release "stopgap-data" every SAVE_EVERY_MIN minutes and
# restored by the next run, so the collector resumes the current hour file (HourlyStore._open).
# Never uploads to Hugging Face: the saved days go to the archive from the VM once it is back.
# Needs GH_TOKEN (contents: write) and gh, both present on GitHub runners.
set -uo pipefail

TAG=stopgap-data
SAVE_EVERY_MIN=${SAVE_EVERY_MIN:-15}
PYTHON=${PYTHON:-.venv/bin/python}
export DATA_DIR=${DATA_DIR:-data}
export RUN_FOR_MINUTES=${RUN_MINUTES:-330}
export RAW_SAMPLE_EVERY_MIN=${RAW_SAMPLE_EVERY_MIN:-360}
export HF_TOKEN="" HF_REPO="" # dry run: never upload from here
WORK=$(mktemp -d)

assets() { gh release view "$TAG" --json assets --jq '.assets[].name' | grep '^data-.*\.tar\.gz$'; }

save() {
  local name old rc
  name="data-$(date -u +%Y%m%dT%H%M%S%NZ).tar.gz" # sortable, unique even within one second
  old=$(assets || true)
  tar --exclude='.*.tmp' --warning=no-file-changed -czf "$WORK/$name" -C "$DATA_DIR" .
  rc=$?
  if [ "$rc" -gt 1 ]; then # 1 = a file changed while read: the archive is still usable
    echo "save: tar failed ($rc)" >&2
    return 1
  fi
  if ! gh release upload "$TAG" "$WORK/$name"; then
    echo "save: upload failed, previous save kept" >&2
    rm -f "$WORK/$name"
    return 1
  fi
  rm -f "$WORK/$name"
  for a in $old; do # only after the upload, and never the file just sent
    [ "$a" = "$name" ] || gh release delete-asset "$TAG" "$a" -y || true
  done
  echo "saved $name"
}

if ! gh release view "$TAG" >/dev/null 2>&1; then
  gh release create "$TAG" --target main --prerelease --title "Stopgap collector data" \
    --notes "Temporary backup of the collector while the Oracle VM is down (December 2026). Données SNCF Voyageurs, licence ODbL." ||
    exit 1
fi

mkdir -p "$DATA_DIR"
last_saved=$(assets | sort | tail -n 1)
if [ -n "$last_saved" ]; then
  # A failed restore must stop the run: a fresh start would replace the saved data.
  gh release download "$TAG" -p "$last_saved" -D "$WORK" || exit 1
  tar -xzf "$WORK/$last_saved" -C "$DATA_DIR" || exit 1
  rm -f "$WORK/$last_saved"
  echo "restored $last_saved"
else
  echo "no saved data yet: fresh start"
fi

"$PYTHON" -m tc &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null' TERM INT
last=$SECONDS
while kill -0 "$pid" 2>/dev/null; do
  sleep 30
  if [ $((SECONDS - last)) -ge $((SAVE_EVERY_MIN * 60)) ] && kill -0 "$pid" 2>/dev/null; then
    save
    last=$SECONDS
  fi
done
wait "$pid"
rc=$?
save || exit 1
exit "$rc"
