#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
name=sikdar-lab
for tool in docker kind kubectl python3 openssl; do command -v "$tool" >/dev/null; done
clusters=$(kind get clusters)
if grep -qx "$name" <<< "$clusters"; then echo 'Lab name already in use. Refusing to reuse it.' >&2; exit 1; fi
work=$(mktemp -d)
export KUBECONFIG="$work/config" LAB_CONTEXT="kind-$name"
kind create cluster --name "$name" --kubeconfig "$KUBECONFIG" --wait 150s
cleanup() {
  if [[ "$1" != 0 ]]; then
    kubectl -n incident-lab get pods -o wide || true
    kubectl -n incident-lab get events --sort-by=.metadata.creationTimestamp | tail -45 || true
  fi
  kind delete cluster --name "$name"
  rm -f "$KUBECONFIG" "$work/password"
  rmdir "$work"
}
trap 'cleanup $?' EXIT
for image in nginx:1.28-alpine python:3.12-alpine postgres:16-alpine; do
  docker exec "${name}-control-plane" crictl pull "docker.io/library/$image"
done
kubectl create namespace incident-lab
openssl rand -hex 24 > "$work/password"
kubectl -n incident-lab create secret generic lab-db --from-file=password="$work/password"
python3 lab.py "$@"
