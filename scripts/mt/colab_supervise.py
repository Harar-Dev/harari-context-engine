#!/usr/bin/env python3
"""Keep a detached Colab job's session alive and pull its checkpoints.

Why: Colab reclaims a runtime when the kernel looks idle - a detached
training process does not count as activity (it already killed two runs).
A small exec probe every few minutes both keeps the session alive and is the
moment to copy newly saved checkpoints to local disk, so a reclamation costs
one checkpoint interval instead of the run.

Usage:
    python3 scripts/mt/colab_supervise.py [--interval 180] [--max-hours 6]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

PROBE = '''import os
d = "{ckpt_dir}"
cks = sorted(x for x in os.listdir(d) if x.startswith("checkpoint-")) if os.path.isdir(d) else []
done = os.path.exists("{done_file}")
print("ALIVE", ",".join(cks), "DONE" if done else "")'''


def colab_exec(code: str, timeout: int = 300) -> str:
    """Run code on the VM and return the last output line ('' on failure)."""
    p = subprocess.run(
        ["colab", "exec", "--timeout", str(timeout)],
        input=code, capture_output=True, text=True,
    )
    lines = [ln.strip() for ln in p.stdout.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt-dir", default="/content/models/mt_ab/nllb-wide-lat-latin")
    ap.add_argument("--done-file", default="/content/results/mt_ab/nllb-wide-lat-latin.zip")
    ap.add_argument("--dest", default="/home/hash/projects/contextmaxxing/inbox/mt_lat")
    ap.add_argument("--interval", type=int, default=180)
    ap.add_argument("--max-hours", type=float, default=6.0)
    args = ap.parse_args(argv)

    os.makedirs(args.dest, exist_ok=True)
    pulled = os.path.join(args.dest, "pulled.txt")
    have = set(open(pulled).read().split()) if os.path.exists(pulled) else set()
    deadline = time.time() + args.max_hours * 3600

    while time.time() < deadline:
        out = ""
        # One empty probe is not a lost session: the kernel can be busy (an
        # epoch-boundary eval blocks exec for minutes) or the CLI can hiccup.
        for attempt in range(3):
            out = colab_exec(PROBE.format(ckpt_dir=args.ckpt_dir, done_file=args.done_file))
            if out.startswith("ALIVE"):
                break
            print(f"[supervise] empty probe ({attempt + 1}/3), retrying", flush=True)
            time.sleep(60)
        if not out.startswith("ALIVE"):
            print("[supervise] session lost", flush=True)
            return 2
        done = "DONE" in out
        cks = [c for c in out.replace("ALIVE", "").replace("DONE", "").replace(",", " ").split() if c]
        for ck in cks:
            if ck in have:
                continue
            print(f"[supervise] pulling {ck}", flush=True)
            colab_exec(
                f'import subprocess\nsubprocess.run(["bash","-lc","cd /content && tar czf ck_{ck}.tgz {args.ckpt_dir}/{ck}"], check=True)\nprint("TARRED")',
                timeout=300,
            )
            r = subprocess.run(
                ["colab", "download", f"content/ck_{ck}.tgz", os.path.join(args.dest, f"{ck}.tgz")],
                capture_output=True, text=True,
            )
            if r.returncode == 0:
                have.add(ck)
                with open(pulled, "a") as f:
                    f.write(ck + "\n")
                print(f"[supervise] saved {ck}", flush=True)
        if done:
            print("[supervise] job done, pulling archive", flush=True)
            subprocess.run(["colab", "download", args.done_file.replace("/content/", "content/"),
                            os.path.join(args.dest, os.path.basename(args.done_file))])
            return 0
        time.sleep(args.interval)
    print("[supervise] gave up after max-hours", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
