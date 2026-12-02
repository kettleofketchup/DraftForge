#!/usr/bin/env bash
# Validate rendered chart manifests against Kubernetes and CRD schemas.
#
#   scripts/helm_kubeconform.sh <rendered.yaml>...
#
# CRDs (Traefik IngressRoute/Middleware) resolve from the datreeio CRDs-catalog
# pinned below. A kind with no schema in either location fails.
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "usage: $0 <rendered.yaml>..." >&2
  exit 2
fi

CRDS_CATALOG_REF=b50f3fbc45169a14b6d2d3f767b32fd96ef4a3fa
crd_schemas="https://raw.githubusercontent.com/datreeio/CRDs-catalog/${CRDS_CATALOG_REF}/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"

cache=${KUBECONFORM_CACHE:-$HOME/.cache/kubeconform}
mkdir -p "$cache"

exec kubeconform -strict -summary -cache "$cache" \
  -schema-location default \
  -schema-location "$crd_schemas" \
  "$@"
