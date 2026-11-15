#!/bin/sh
set -eu

FHIR_URL="${FHIR_BASE_URL%/}"
mkdir -p /state

until curl -fsS "$FHIR_URL/metadata" >/dev/null; do
  echo "Waiting for HAPI FHIR..."
  sleep 5
done

import_bundle() {
  bundle="$1"
  name="$(basename "$bundle")"
  marker="/state/$name.imported"

  if [ -f "$marker" ]; then
    echo "Skipping already imported bundle: $name"
    return 0
  fi

  echo "Importing bundle: $name"
  response="$(mktemp)"
  status="$(curl --silent --show-error --retry 5 \
    -H "Content-Type: application/fhir+json" \
    --data-binary "@$bundle" \
    -o "$response" \
    -w "%{http_code}" \
    "$FHIR_URL/" || true)"
  status="${status:-000}"

  if [ "$status" -lt 200 ] || [ "$status" -ge 300 ] ||
     grep -Eq '"status": "[45][0-9][0-9]' "$response"; then
    echo "FHIR import failed for $name (HTTP $status):" >&2
    cat "$response" >&2
    rm -f "$response"
    return 1
  fi

  rm -f "$response"
  touch "$marker"
}

# Patient transaction bundles contain conditional references to these resources.
for bundle in /data/fhir/hospitalInformation*.json /data/fhir/practitionerInformation*.json; do
  [ -f "$bundle" ] || continue
  import_bundle "$bundle"
done

for bundle in /data/fhir/*.json; do
  case "$bundle" in
    /data/fhir/hospitalInformation*.json|/data/fhir/practitionerInformation*.json)
      continue
      ;;
  esac
  import_bundle "$bundle"
done

echo "FHIR import completed."
