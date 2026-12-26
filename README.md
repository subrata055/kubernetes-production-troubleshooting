# Kubernetes production troubleshooting lab

[![Validation](https://github.com/subrata055/kubernetes-production-troubleshooting/actions/workflows/validate.yml/badge.svg)](https://github.com/subrata055/kubernetes-production-troubleshooting/actions/workflows/validate.yml)

Practice eight incident patterns on a disposable, single-node **kind** cluster. These are synthetic drills, not client incidents. Each test waits for a specific failure signal, applies a correction and checks recovery.

## Run it

Use a Linux development machine with Docker, kind 0.30, kubectl, Python 3.10+, OpenSSL and Bash. Allow a few minutes for image pulls. No AWS account is needed.

```bash
python3 -m unittest -v
python3 lab.py render > rendered.yaml
bash run.sh memory rollout
# Or exercise all eight in a fresh cluster
bash run.sh
```

[The runner](run.sh) refuses an existing cluster with the same name. It creates a dedicated kubeconfig and namespace, preloads images and deletes the cluster it created on exit. Failures print events before cleanup. If interrupted during creation, inspect `kind get clusters` before manually retiring your own lab. Never run fault scenarios on a shared or production cluster.

## Incident runbook

| Scenario | Failure and evidence | Recovery and prevention |
| --- | --- | --- |
| crash | A process exits on missing configuration. Inspect previous logs and CrashLoopBackOff. | Restore the entry point, then add a configuration preflight check. |
| memory | A 128 MiB allocation exceeds a 40 MiB limit. Check the last termination reason for OOMKilled. | Restore the bounded web workload. Profile peak usage before setting requests and limits. |
| image | A nonexistent registry yields ErrImagePull or ImagePullBackOff. | Revert to the preloaded image. Verify registry access and release tags before rollout. |
| pending | No node has the requested pool label. Inspect Unschedulable events. | Remove the impossible selector and check placement policy against node labels. |
| rollout | A readiness probe hits the wrong port while the old revision serves. | Use rollout undo and wait for the healthy revision. Validate the probe against the container port in CI. |
| cpu | A time-limited loop hits a 100m quota. Inspect throttling in cpu.stat on cgroup v2. | Stop the loop and restore the service. Compare CPU requests, throttling and latency before tuning scaling. |
| gateway | An NGINX reverse proxy returns HTTP 502 from an incorrect upstream port. | Correct the route, restart and require a successful HTTP response. This simulates the proxy layer without an Ingress controller. |
| database | A PostgreSQL role with a zero connection allowance rejects a new session. | Restore a small allowance and verify SELECT 1. This models exhausted capacity without flooding the server. In production inspect pool use and long transactions first. |

## Triage sequence

Use these read-only checks with the lab's isolated kubeconfig while a scenario is active. The runner keeps it separate from the default context.

```bash
kubectl -n incident-lab get pods -o wide
kubectl -n incident-lab get events --sort-by=.metadata.creationTimestamp
kubectl -n incident-lab logs deployment/crash --previous
kubectl -n incident-lab rollout history deployment/rollout
```

[Implementation](lab.py) · [Safety checks](test_lab.py) · [RCA template](incident-report.md) · [Professional portfolio](https://portfoliosubratasikdar.vercel.app/recruiter/)
