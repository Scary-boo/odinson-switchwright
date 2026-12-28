"""Reproducible benchmark: every task is run on every model with objective, automatic checks.

    python benchmarks/run_benchmark.py --config my.json --out results.json [--repeat 1]

Each model is forced by excluding all others, so differences are the model's, not the router's.
Reported per (model, task): pass/fail, latency, token counts (None = provider did not report them), and the
configured local-resource weight. Scores say nothing about models outside these tasks.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from odinson_switchwright.config import build_system, load_config      # noqa: E402
from odinson_switchwright.models import TaskProfile                      # noqa: E402


def strip_fence(t: str) -> str:
    m = re.search(r"```(?:\w+)?\n(.*?)```", t, re.S)
    return (m.group(1) if m else t).strip()


def run_check(spec: dict, text: str) -> bool:
    k = spec["type"]
    t = text.strip()
    if k == "exact":
        return t.strip("`\"' .") == spec["value"]
    if k == "regex":
        return re.search(spec["value"], t) is not None
    if k == "all_regex":
        return all(re.search(v, t) for v in spec["values"])
    if k == "json_keys":
        try:
            d = json.loads(strip_fence(t))
            return isinstance(d, dict) and all(x in d for x in spec["keys"])
        except ValueError:
            return False
    if k == "python":
        with tempfile.TemporaryDirectory() as td:
            Path(td, "t.py").write_text(strip_fence(t) + "\n" + spec["tests"] + "\n", encoding="utf-8")
            flags = 0x08000000 if os.name == "nt" else 0
            try:
                r = subprocess.run([sys.executable, "-I", "t.py"], cwd=td, capture_output=True, timeout=20,
                                   stdin=subprocess.DEVNULL, creationflags=flags)
            except subprocess.TimeoutExpired:
                return False
            return r.returncode == 0
    raise ValueError(k)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--tasks", default=str(Path(__file__).with_name("tasks.json")))
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--base-dir", default=None)
    a = ap.parse_args()
    cfg = load_config(a.config)
    base = a.base_dir or tempfile.mkdtemp(prefix="odinson-switchwright-bench-")
    s = build_system(cfg, base)
    ids = list(s.router.models)
    tasks = json.loads(Path(a.tasks).read_text(encoding="utf-8"))
    rows = []
    for t in tasks:
        for mid in ids:
            for rep in range(a.repeat):
                others = [x for x in ids if x != mid]
                prof = TaskProfile(t["kind"], t.get("complexity", 0.5), t.get("importance", 0.5))
                t0 = time.time()
                r = s.executor.call(prof, t["prompt"], exclude_models=others, max_attempts=1, label=f"bench:{t['id']}",
                                    timeout=180)
                ok = bool(r.ok and run_check(t["check"], r.text))
                rows.append({"task": t["id"], "kind": t["kind"], "model": mid, "rep": rep, "call_ok": r.ok, "pass": ok,
                             "latency_s": round(r.latency or (time.time() - t0), 2), "tokens_in": r.tokens_in,
                             "tokens_out": r.tokens_out, "error": r.error})
                print(json.dumps(rows[-1]), flush=True)
    summ = {}
    for r in rows:
        x = summ.setdefault(r["model"], {"n": 0, "passed": 0, "lat": []})
        x["n"] += 1; x["passed"] += r["pass"]; x["lat"].append(r["latency_s"])
    models = s.router.models
    out = {"summary": {k: {"passed": v["passed"], "of": v["n"], "mean_latency_s": round(sum(v["lat"]) / len(v["lat"]), 2),
                           "local_resource_weight": models[k].resource, "billing": models[k].billing}
                       for k, v in summ.items()}, "rows": rows}
    Path(a.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out["summary"], indent=1))


if __name__ == "__main__":
    main()
