"""Reproduce and recover from bounded failures on a disposable kind cluster."""
import json
import os
import subprocess
import sys
import time

CONTEXT = "kind-sikdar-lab"
NS = "incident-lab"
SCENARIOS = ("crash", "memory", "image", "pending", "rollout", "cpu", "gateway", "database")
NGINX = "nginx:1.28-alpine"
PYTHON = "python:3.12-alpine"
POSTGRES = "postgres:16-alpine"


def deployment(case, broken=False):
    if case not in SCENARIOS:
        raise ValueError(case)
    label = {"app": case}
    container = {
        "name": "web", "image": NGINX, "imagePullPolicy": "IfNotPresent",
        "resources": {"requests": {"cpu": "10m", "memory": "16Mi"},
                      "limits": {"cpu": "250m", "memory": "96Mi"}},
        "readinessProbe": {"httpGet": {"path": "/", "port": 80}, "periodSeconds": 2},
    }
    spec = {"containers": [container], "automountServiceAccountToken": False,
            "terminationGracePeriodSeconds": 2}
    if case == "database":
        container.update(image=POSTGRES, name="db", args=["-c", "max_connections=10"],
                         env=[{"name": "POSTGRES_PASSWORD", "valueFrom": {
                             "secretKeyRef": {"name": "lab-db", "key": "password"}}}],
                         readinessProbe={"exec": {"command": ["pg_isready", "-U", "postgres", "-h", "127.0.0.1"]},
                                         "periodSeconds": 2})
        container["resources"]["limits"]["memory"] = "256Mi"
    elif case == "gateway":
        container["volumeMounts"] = [{"name": "proxy", "mountPath": "/etc/nginx/conf.d"}]
        spec["volumes"] = [{"name": "proxy", "configMap": {"name": "routes"}}]
        container["readinessProbe"]["httpGet"]["path"] = "/ready"
    elif broken:
        if case == "crash":
            container["command"] = ["sh", "-c", "echo Missing configuration >&2; exit 1"]
        if case in ("cpu", "memory"):
            code = ("a=bytearray(128*1024*1024)" if case == "memory"
                    else "import time\nend=time.monotonic()+90\nwhile time.monotonic()<end: pass")
            container.update(image=PYTHON, command=["python", "-c", code])
            container.pop("readinessProbe")
            container["resources"]["limits"] = {"memory": "40Mi", "cpu": "100m"}
        if case == "image":
            container["image"] = "registry.invalid/demo:no-such-tag"
        if case == "pending":
            spec["nodeSelector"] = {"lab.example.com/pool": "absent"}
        if case == "rollout":
            container["readinessProbe"]["httpGet"]["port"] = 9999
    return {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": case, "namespace": NS},
            "spec": {"replicas": 1, "selector": {"matchLabels": label},
                     "template": {"metadata": {"labels": label}, "spec": spec}}}


def kubectl(*args, payload=None, check=True):
    return subprocess.run(["kubectl", "--context", CONTEXT, "-n", NS, *args], input=payload,
                          capture_output=True, text=True, check=check, timeout=125)


def apply(obj):
    kubectl("apply", "-f", "-", payload=json.dumps(obj))


def pods(case):
    return json.loads(kubectl("get", "pods", "-l", f"app={case}", "-o", "json").stdout)["items"]


def wait_for(probe, label, seconds=100):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if probe():
            print("Observed:", label, flush=True)
            return
        time.sleep(2)
    raise TimeoutError(label)


def rollout(case):
    kubectl("rollout", "status", f"deployment/{case}", "--timeout=100s")


def observed(case):
    for pod in pods(case):
        status = pod["status"]
        if case == "pending" and any(x.get("reason") == "Unschedulable"
                                     for x in status.get("conditions", [])):
            return True
        for cs in status.get("containerStatuses", []):
            reason = cs["state"].get("waiting", {}).get("reason")
            if case == "crash" and reason == "CrashLoopBackOff":
                return True
            if case == "image" and reason in ("ImagePullBackOff", "ErrImagePull"):
                return True
            if case == "memory" and cs.get("lastState", {}).get("terminated", {}).get("reason") == "OOMKilled":
                return True
            if case == "cpu" and "running" in cs["state"]:
                result = kubectl("exec", pod["metadata"]["name"], "--", "cat",
                                 "/sys/fs/cgroup/cpu.stat", check=False)
                fields = dict(line.split() for line in result.stdout.splitlines())
                if int(fields.get("nr_throttled", 0)) > 0:
                    return True
            if case == "rollout" and not cs["ready"] and "running" in cs["state"]:
                events = kubectl("get", "events", "--field-selector",
                                 "involvedObject.name=" + pod["metadata"]["name"]).stdout
                if "Readiness probe failed" in events:
                    return True
    return False


def gateway():
    def configure(port):
        conf = ("server { listen 80; location /ready { return 200; } "
                "location / { proxy_pass http://127.0.0.1:" + str(port) + "; } } "
                "server { listen 8080; location / { return 200 'healthy'; } }")
        apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "routes"},
               "data": {"default.conf": conf}})

    def request():
        return kubectl("exec", "deployment/gateway", "--", "wget", "-qO-", "http://127.0.0.1/",
                       check=False)

    configure(8081)
    apply(deployment("gateway"))
    rollout("gateway")
    if "502" not in request().stderr:
        raise RuntimeError("Expected 502 from the reverse proxy")
    print("Observed: HTTP 502")
    configure(8080)
    kubectl("rollout", "restart", "deployment/gateway")
    rollout("gateway")
    wait_for(lambda: request().stdout == "healthy", "HTTP 200 from corrected upstream")


def database():
    apply(deployment("database"))
    rollout("database")

    def query(sql, check=True):
        return kubectl("exec", "deployment/database", "--", "psql", "-U", "postgres",
                       "-At", "-v", "ON_ERROR_STOP=1", "-c", sql, check=check)

    query("CREATE ROLE demo LOGIN CONNECTION LIMIT 0")
    # Local socket authentication in the throwaway PostgreSQL image.
    def connect():
        return kubectl("exec", "deployment/database", "--", "psql", "-U", "demo",
                       "-d", "postgres", "-Atc", "SELECT 1", check=False)
    if "too many connections" not in connect().stderr:
        raise RuntimeError("Role limit failed to reject a connection")
    print("Observed: role connection limit reached")
    query("ALTER ROLE demo CONNECTION LIMIT 2")
    wait_for(lambda: connect().stdout.strip() == "1", "SQL query succeeds")


def run(case):
    print("Testing", case, flush=True)
    if case == "gateway":
        gateway()
    elif case == "database":
        database()
    else:
        if case == "rollout":
            apply(deployment(case))
            rollout(case)
        apply(deployment(case, True))
        wait_for(lambda: observed(case), case)
        if case == "rollout":
            kubectl("rollout", "undo", "deployment/rollout")
        else:
            apply(deployment(case))
        rollout(case)
    print("Recovered:", case, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["render"]:
        for scenario in SCENARIOS:
            for broken in (False, True):
                print("---")
                print(json.dumps(deployment(scenario, broken)))
    else:
        if os.environ.get("LAB_CONTEXT") != CONTEXT or not os.environ.get("KUBECONFIG"):
            sys.exit("Use run.sh with a new disposable cluster")
        try:
            for case in (sys.argv[1:] or SCENARIOS):
                if case not in SCENARIOS:
                    sys.exit("Unknown scenario")
                run(case)
        except subprocess.CalledProcessError as err:
            print(err.stderr, file=sys.stderr)
            raise
