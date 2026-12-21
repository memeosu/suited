"""Does the app keep serving while Kubernetes replaces or restarts its pods? Traffic runs the
whole time, and every request is counted.

    python deploy/k8s/resilience.py                 # against the release "suited" on kind

Three events, one after another, each with traffic running:

1. A rolling update of the API (``kubectl rollout restart``), as when a new version ships.
   Every request must succeed: new copies take traffic only once ready, old ones keep serving
   until the Service has stopped sending them any.
2. An API pod evicted, as when a node is drained for maintenance. Every request must succeed,
   and the evicted pod must shut down by itself (its preStop pause, then a clean exit on
   SIGTERM), well before Kubernetes would kill it at the end of its grace period.
3. A crash: the API's server process in one pod is killed outright (SIGKILL, as the kernel's
   out-of-memory killer does). Requests on their way to that copy fail until the Service stops
   routing to it, or until the restarted server is listening again. Kubernetes must restart the
   container, the outage must stay within what the chart's probes allow, and nothing may fail
   once the pod is ready again.

Traffic: clients calling /health as fast as they can (routing, at volume), and one paced client
calling an equity request (Redis cache) and a saved game (Postgres). The pacing keeps it under
the API's own rate limit of 120 requests a minute per address, which would otherwise answer 429.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from typing import Self

# Longest a crash may leave requests failing, from the kill to the last failure. The kubelet
# usually sees the dead container within a second or two and takes the pod out of the Service;
# on a busy CI runner that has taken over 5 s. If it never noticed, the readiness probe would:
# 2 failures 5 s apart (templates/api.yaml), so 10 s is the most the chart allows.
CRASH_OUTAGE_LIMIT_S = 10.0
# Longest an evicted pod may take to disappear: its 5 s preStop pause, then a clean shutdown.
# The grace period is 30 s, so a pod that ignores SIGTERM and is killed at the end fails this.
EVICTED_GONE_LIMIT_S = 15.0
# The paced client: one request a second, equity and the game in turn, 60 a minute.
PACED_INTERVAL_S = 1.0


def kubectl(*args: str, timeout: float = 300) -> str:
    return subprocess.run(
        ["kubectl", *args], check=True, capture_output=True, text=True, timeout=timeout
    ).stdout


class Traffic:
    def __init__(self, api: str, game_id: str, token: str, fast_clients: int = 4):
        health = urllib.request.Request(f"{api}/health")
        game = urllib.request.Request(
            f"{api}/api/v1/games/{game_id}", headers={"X-Player-Token": token}
        )
        equity = urllib.request.Request(
            f"{api}/api/v1/equity",
            data=json.dumps({"players": ["AsKs", "QhQd"], "board": "Qs7d2c"}).encode(),
            headers={"content-type": "application/json"},
        )
        self.clients = [([health], 0.0)] * fast_clients + [([equity, game], PACED_INTERVAL_S)]
        self.ok: Counter = Counter()
        self.failures: list[tuple[float, str]] = []  # (time, what)
        self._stop = threading.Event()
        self._lock = threading.Lock()

    @staticmethod
    def _name(req: urllib.request.Request) -> str:
        path = req.full_url.split("/api/v1", 1)
        return path[1].split("/")[1] if len(path) > 1 else "health"

    def _run(self, requests: list[urllib.request.Request], pause: float) -> None:
        i = 0
        while not self._stop.is_set():
            req = requests[i % len(requests)]
            i += 1
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    ok, what = resp.status == 200, str(resp.status)
            except urllib.error.HTTPError as exc:
                ok, what = False, f"HTTP {exc.code}"
            except OSError as exc:  # refused, reset, timed out
                ok, what = False, type(exc).__name__
            with self._lock:
                if ok:
                    self.ok[self._name(req)] += 1
                else:
                    self.failures.append((time.monotonic(), f"{self._name(req)}: {what}"))
            if pause:
                self._stop.wait(pause)

    def __enter__(self) -> Self:
        self.ok.clear()
        self.failures.clear()
        self._stop.clear()
        self._threads = [threading.Thread(target=self._run, args=c) for c in self.clients]
        for t in self._threads:
            t.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        for t in self._threads:
            t.join()

    def summary(self) -> str:
        parts = ", ".join(f"{n} {k}" for k, n in sorted(self.ok.items()))
        return f"{sum(self.ok.values())} ok ({parts}), {len(self.failures)} failed"

    def failure_lines(self) -> list[str]:
        return [f"       {n} x {what}" for what, n in Counter(w for _, w in self.failures).items()]


def api_pods(release: str) -> list[dict]:
    selector = f"app.kubernetes.io/instance={release},app.kubernetes.io/component=api"
    pods = json.loads(kubectl("get", "pods", "-l", selector, "-o", "json"))["items"]
    return [p for p in pods if not p["metadata"].get("deletionTimestamp")]


def ready(pod: dict) -> bool:
    conditions = pod["status"].get("conditions", [])
    return any(c["type"] == "Ready" and c["status"] == "True" for c in conditions)


def restarts(pod: dict) -> int:
    return sum(c.get("restartCount", 0) for c in pod["status"].get("containerStatuses", []))


def wait_all_ready(release: str, want: int, timeout: float = 180) -> float:
    """Seconds until ``want`` API pods are all ready."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        pods = api_pods(release)
        if len(pods) == want and all(ready(p) for p in pods):
            return time.monotonic() - started
        time.sleep(0.5)
    raise SystemExit(f"FAIL the API did not get back to {want} ready pods in {timeout:.0f} s")


def wait_gone(name: str, timeout: float = 60) -> float:
    """Seconds until the pod ``name`` no longer exists."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        if not kubectl("get", "pod", name, "--ignore-not-found", "-o", "name").strip():
            return time.monotonic() - started
        time.sleep(0.5)
    return float("inf")


def check(name: str, passed: bool, detail: str, extra: list[str] = ()) -> bool:
    print(f"{'ok  ' if passed else 'FAIL'} {name}: {detail}")
    for line in extra:
        print(line)
    return passed


def node_pid(node: str, pod: dict) -> str:
    """The API container's process id on the kind node."""
    status = next(c for c in pod["status"]["containerStatuses"] if c["name"] == "api")
    container_id = status["containerID"].split("://", 1)[1]
    inspect = ["crictl", "inspect", "-o", "go-template", "--template", "{{.info.pid}}"]
    return subprocess.run(
        ["docker", "exec", node, *inspect, container_id],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    # 127.0.0.1, not localhost: on Windows, Python tries IPv6 first and waits 2 s per request.
    p.add_argument("--api", default="http://127.0.0.1:8080")
    p.add_argument("--release", default="suited")
    p.add_argument(
        "--node",
        default="suited-control-plane",
        help="the kind node's Docker container, where the crash is caused",
    )
    args = p.parse_args(argv)
    api, release = args.api.rstrip("/"), args.release
    deployment = f"deployment/{release}-api"

    new_game = urllib.request.Request(
        f"{api}/api/v1/games", data=b"{}", headers={"content-type": "application/json"}
    )
    with urllib.request.urlopen(new_game, timeout=30) as resp:
        created = json.load(resp)
    want = len(api_pods(release))
    wait_all_ready(release, want)
    traffic = Traffic(api, created["game"]["id"], created["token"])
    print(f"{want} API pods ready; traffic: 4 clients on /health, 1 paced on equity and a game")
    passed = True

    # 1. Rolling update: every pod replaced, one at a time.
    started = time.monotonic()
    with traffic:
        time.sleep(2)
        kubectl("rollout", "restart", deployment)
        kubectl("rollout", "status", deployment, "--timeout=300s")
        time.sleep(3)
    took = time.monotonic() - started
    passed &= check(
        "rolling update",
        not traffic.failures,
        f"{traffic.summary()} in {took:.0f} s",
        traffic.failure_lines(),
    )

    # 2. Eviction: a graceful delete, as a node drain does.
    victim = api_pods(release)[0]["metadata"]["name"]
    started = time.monotonic()
    with traffic:
        time.sleep(2)
        kubectl("delete", "pod", victim, "--wait=false")
        gone = wait_gone(victim)
        wait_all_ready(release, want)
        time.sleep(3)
    took = time.monotonic() - started
    passed &= check(
        f"pod evicted ({victim})",
        not traffic.failures,
        f"{traffic.summary()} in {took:.0f} s",
        traffic.failure_lines(),
    )
    passed &= check(
        "evicted pod shut down by itself",
        gone <= EVICTED_GONE_LIMIT_S,
        f"gone {gone:.1f} s after the delete (at most {EVICTED_GONE_LIMIT_S:.0f} s; "
        "the grace period is 30 s)",
    )

    # 3. Crash: the server process killed with no chance to finish its requests. Inside its own
    # container it is process 1, which a signal sent from in there cannot kill, so the kill
    # comes from the node, by the container's process id there.
    pod = api_pods(release)[0]
    victim, before = pod["metadata"]["name"], restarts(pod)
    pid = node_pid(args.node, pod)
    with traffic:
        time.sleep(2)
        killed = time.monotonic()
        subprocess.run(["docker", "exec", args.node, "kill", "-9", pid], check=True, timeout=60)
        time.sleep(2)
        recovered = killed + 2 + wait_all_ready(release, want)
        time.sleep(5)
    after = next(p for p in api_pods(release) if p["metadata"]["name"] == victim)
    passed &= check(
        "crashed container restarted",
        restarts(after) > before,
        f"restarts {before} -> {restarts(after)}, all pods ready "
        f"{recovered - killed:.1f} s after the kill",
    )
    last = max((t for t, _ in traffic.failures), default=killed)
    outage = last - killed
    late = [w for t, w in traffic.failures if t > recovered]
    passed &= check(
        f"crash ({victim})",
        outage <= CRASH_OUTAGE_LIMIT_S and not late,
        f"{traffic.summary()}; failures for {outage:.1f} s after the kill "
        f"(at most {CRASH_OUTAGE_LIMIT_S:.0f} s), {len(late)} after recovery",
        traffic.failure_lines(),
    )

    print("all checks passed" if passed else "some checks FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
