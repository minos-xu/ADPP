"""Host-side sequential cold probes of the two disposable lab replicas only."""

import csv
import subprocess
import sys
import time
from pathlib import Path

BASE = "adpp-v1-e5"
CANDIDATE = BASE + "-warm"
PROBE = """
import httpx, sys, time, json
url='http://'+sys.argv[1]+':8080'
t=time.perf_counter
with httpx.Client(trust_env=False,timeout=5) as client:
    deadline=t()+60
    while True:
        try:
            if client.get(url+'/health').status_code==200:break
        except httpx.HTTPError:pass
        if t()>deadline:raise RuntimeError('embedding not ready')
        time.sleep(.1)
    print('ready',flush=True)
    input()
    for i in range(7):
        started=t()
        response=client.post(url+'/v1/embeddings',json={'model':'intfloat/multilingual-e5-small','input':['query: UMAP 对新数据如何变换？']})
        response.raise_for_status()
        assert len(response.json()['data'][0]['embedding'])==384
        print(round((t()-started)*1000,2),flush=True)
        input()
"""


def counters(pid):
    stats = Path(f"/proc/{pid}/stat").read_text().split()
    swap = [
        int(l.split()[1])
        for l in Path("/proc/vmstat").read_text().splitlines()
        if l.startswith(("pswpin ", "pswpout "))
    ]
    return [int(stats[9]), int(stats[11]), *swap]


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def probe(container, writer, trial):
    running = docker("inspect", "-f", "{{.State.Running}}", container)
    if running == "true":
        raise RuntimeError("test instance must be stopped")
    t = time.monotonic()
    docker("start", container)
    try:
        pid = int(docker("inspect", "-f", "{{.State.Pid}}", container))
        with subprocess.Popen(
            [
                "docker",
                "exec",
                "-i",
                "adpp-v1-run",
                "python",
                "-B",
                "-c",
                PROBE,
                container,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as client:
            assert client.stdout.readline().strip() == "ready"
            startup = round((time.monotonic() - t) * 1000)
            for i in range(7):
                start = counters(pid)
                print("", file=client.stdin, flush=True)
                ms = float(client.stdout.readline())
                delta = [b - a for b, a in zip(counters(pid), start)]
                writer.writerow(
                    ["B0" if container == BASE else "V1", trial, startup, i, ms, *delta]
                )
                sys.stdout.flush()
            print("", file=client.stdin, flush=True)
            assert client.wait(timeout=10) == 0
    finally:
        docker("stop", container)


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        [
            "arm",
            "trial",
            "ready_ms",
            "index",
            "ms",
            "minor",
            "major",
            "swap_in",
            "swap_out",
        ]
    )
    assert docker("inspect", "-f", "{{.Image}}", BASE) == docker(
        "inspect", "-f", "{{.Image}}", CANDIDATE
    )
    docker("stop", BASE, CANDIDATE)
    for j, pair in enumerate(
        [(BASE, CANDIDATE), (CANDIDATE, BASE), (BASE, CANDIDATE)], 1
    ):
        for container in pair:
            probe(container, writer, j)
