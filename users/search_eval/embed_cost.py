"""
What it costs to turn a search into a vector on CPU: memory and time.

    python -m users.search_eval.embed_cost <model folder>

It runs in the environment of embed.py (requirements-embed.txt), on Linux,
because it reads the memory from /proc. One thread: production has a tenth of
a CPU, so more threads would only wait for each other. The time that matters
there is the CPU time, which is what the plan limits: with a tenth of a CPU,
1 ms of work takes about 10 ms.
"""
import json
import platform
import sys
import time
from importlib.metadata import version

import numpy as np

from .dataset import load_queries
from .embed import PACKAGES, check_files, embed, load_model, load_tokenizer
from .vectors import QUERY_PREFIX

ROUNDS = 5


def memory_mb():
    """Resident memory now and its peak since the process started, in MB."""
    fields = {}
    with open("/proc/self/status", encoding="ascii", errors="replace") as status:
        for line in status:
            name, _, value = line.partition(":")
            if name in ("VmRSS", "VmHWM"):
                fields[name] = int(value.split()[0]) / 1024
    return round(fields["VmRSS"]), round(fields["VmHWM"])


def measure(folder):
    check_files(folder)
    steps = {"python and numpy": memory_mb()}

    start, cpu = time.perf_counter(), time.process_time()
    tokenizer = load_tokenizer(folder)
    steps["with the tokenizer"] = memory_mb()
    model = load_model(folder)
    steps["with the model too"] = memory_mb()
    load = {"wall_s": time.perf_counter() - start, "cpu_s": time.process_time() - cpu}

    texts = [QUERY_PREFIX + query.text for query in load_queries()]
    embed(texts[0], tokenizer, model)  # the first one reserves the working memory
    cpu_ms = []
    for _ in range(ROUNDS):
        for text in texts:
            cpu = time.process_time()
            embed(text, tokenizer, model)
            cpu_ms.append((time.process_time() - cpu) * 1000)
    steps["after the searches"] = memory_mb()

    return {
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "versions": {name: version(name) for name in PACKAGES},
        "memory_mb (now, peak)": steps,
        "load": {name: round(value, 2) for name, value in load.items()},
        "searches": len(cpu_ms),
        "cpu_ms_per_search": {
            "median": round(float(np.median(cpu_ms)), 1),
            "p95": round(float(np.percentile(cpu_ms, 95)), 1),
            "max": round(max(cpu_ms), 1),
        },
    }


if __name__ == "__main__":
    print(json.dumps(measure(sys.argv[1]), indent=1))
