#!/usr/bin/env bash
# Force Karpenter to provision an extra node by creating Pending CPU demand,
# then clean up so consolidation can remove the node.
#
# Usage:
#   ./scripts/demo-karpenter-scale.sh          # create load
#   ./scripts/demo-karpenter-scale.sh cleanup  # delete load

set -euo pipefail

NS="${KARPENTER_DEMO_NS:-karpenter-demo}"
ACTION="${1:-apply}"

case "${ACTION}" in
  apply|up|create)
    kubectl create namespace "${NS}" --dry-run=client -o yaml | kubectl apply -f -
    # 3 replicas × 2 CPU requests ≈ more than one free t3.xlarge after system pods.
    cat <<EOF | kubectl apply -f -
apiVersion: apps/v1
kind: Deployment
metadata:
  name: inflate
  namespace: ${NS}
  labels:
    lab: karpenter-demo
spec:
  replicas: 3
  selector:
    matchLabels:
      app: inflate
  template:
    metadata:
      labels:
        app: inflate
        lab: karpenter-demo
    spec:
      terminationGracePeriodSeconds: 0
      containers:
        - name: pause
          image: public.ecr.aws/eks-distro/kubernetes/pause:3.9
          resources:
            requests:
              cpu: "2"
              memory: 256Mi
EOF
    echo
    echo "Created ${NS}/inflate (3 pods × 2 CPU)."
    echo "Watch Karpenter provision:"
    echo "  kubectl get nodes -w"
    echo "  kubectl get nodeclaims -w"
    echo "  kubectl -n ${NS} get pods -o wide -w"
    echo
    echo "When done: ./scripts/demo-karpenter-scale.sh cleanup"
    ;;
  cleanup|down|delete)
    kubectl delete deployment inflate -n "${NS}" --ignore-not-found
    kubectl delete namespace "${NS}" --ignore-not-found
    echo "Removed demo load. Karpenter should consolidate empty nodes after consolidateAfter (5m)."
    kubectl get nodes -o wide
    ;;
  *)
    echo "usage: $0 [apply|cleanup]" >&2
    exit 1
    ;;
esac
