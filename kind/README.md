# Kind lab cluster

Local Kubernetes lab used by the triage agent in this book.

| Resource | Symptom | Root cause |
|---|---|---|
| Pod `crashloop-test` | CrashLoopBackOff | Container exits `1` after `sleep 5` |
| Pod `my-nginx` | ImagePullBackOff | Bad image name `nginx1` |
| Service `broken-service` | No endpoints | Selector `app: wrong-label` |

## Quick start

From the **repository root**:

```bash
chmod +x kind/scripts/*.sh
./kind/scripts/setup.sh      # create cluster + seed workloads
./kind/scripts/verify.sh     # confirm the three failure modes
./kind/scripts/reset.sh      # recreate workloads without deleting the cluster
./kind/scripts/teardown.sh   # delete the kind cluster
```

Full narrative walkthrough: [chapters/01-setting-up-kind.md](../chapters/01-setting-up-kind.md).
