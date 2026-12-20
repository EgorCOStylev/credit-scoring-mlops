#!/usr/bin/env bash
set -euo pipefail
namespace=$1
share=$2
[[ "$namespace" == staging || "$namespace" == production ]]
[[ "$HOST" =~ ^[a-z0-9.-]+$ && "$HOST" != scoring.example.org ]]
revision="$GITHUB_SHA-$GITHUB_RUN_ID"
registry="ghcr.io/${GITHUB_REPOSITORY,,}"
k() { kubectl -n "$namespace" "$@"; }
k get secret scoring-auth scoring-tls -o name
sed -i "s/scoring.example.org/$HOST/g" deploy/k8s/app.yaml
sed -i "s|example/|$registry/|g;s/newTag: local/newTag: '$revision'/g;s/REVISION=local/REVISION=$revision/;s/INT8_PERCENT=0/INT8_PERCENT=$share/" deploy/k8s/kustomization.yaml
k apply -k deploy/k8s
for app in backend frontend; do
  k rollout status deployment/"$app" --timeout=240s
done
for i in 1 2 3; do
  k get --raw "/api/v1/namespaces/$namespace/services/http:backend:8000/proxy/health" | grep -q '"ready":true'
  sleep 5
done
