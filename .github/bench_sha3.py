#!/usr/bin/env python3
"""A/B benchmark: scalar vs ARMv8 SHA-3 Keccak permutation (PR #6255).

Builds once per machine, then runs `botan speed` twice with the SAME binary:
  - native:  default dispatch
  - scalar:  --clear-cpuid=armv8sha3

Uses the default (text) speed format because it prints the provider string
(e.g. "SHA-3(256) hash armv8sha3 ... MiB/sec"), which is also our proof that
dispatch actually happened. JSON output omits the provider.

Native execution only. Repeats and reports medians (shared CI hosts are noisy).

Usage: bench_sha3.py --botan ./botan --repeats 5 --msec 2000
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys

ALGOS = ["SHA-3(256)", "SHA-3(512)", "SHAKE-128(256)", "SHAKE-256(512)"]
# e.g. "SHA-3(512) hash armv8sha3 buffer size 1024 bytes: 433.123 MiB/sec ..."
LINE_RE = re.compile(r"^(\S+)\s+(\S+)\s+(\S+)\s+buffer size\s+(\d+)\s+bytes:\s+([\d.]+)\s+MiB/sec")


def run_speed(botan, msec, clear_cpuid):
    cmd = [botan, "speed", f"--msec={msec}", "--buf-size=1024"]
    if clear_cpuid:
        cmd.append(f"--clear-cpuid={clear_cpuid}")
    cmd += ALGOS
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if out.returncode != 0:
        raise RuntimeError(f"botan speed failed ({out.returncode}): {out.stderr[:800]}")
    rows = {}
    cpuid_line = ""
    for line in out.stdout.splitlines():
        if line.startswith("CPUID:"):
            cpuid_line = line.strip()
        m = LINE_RE.match(line)
        if m and m.group(4) == "1024":
            name, _op, provider, _buf, mib = m.groups()
            rows[name] = {"provider": provider, "mib_per_sec": float(mib)}
    if not rows:
        print(out.stdout[:3000], file=sys.stderr)
        raise RuntimeError("no SHA-3 rows parsed from speed output")
    return rows, cpuid_line


def median_profile(samples):
    result = {}
    for algo in samples[0]:
        vals = [s[algo]["mib_per_sec"] for s in samples if algo in s]
        result[algo] = {
            "provider": samples[0][algo]["provider"],
            "median_mib_per_sec": round(statistics.median(vals), 1),
            "min_mib_per_sec": round(min(vals), 1),
            "max_mib_per_sec": round(max(vals), 1),
            "n": len(vals),
            "samples": [round(v, 1) for v in vals],
        }
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--botan", default="./botan")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--msec", type=int, default=2000)
    ap.add_argument("--clear-cpuid", default="armv8sha3")
    args = ap.parse_args()

    botan = os.path.abspath(args.botan)
    profiles = {}
    cpuids = {}
    for label, clear in [("native", ""), ("scalar", args.clear_cpuid)]:
        samples = []
        for i in range(args.repeats):
            print(f"[{label}] run {i + 1}/{args.repeats} ...", flush=True)
            rows, cpuid_line = run_speed(botan, args.msec, clear)
            cpuids[label] = cpuid_line
            samples.append(rows)
            for algo, v in rows.items():
                print(f"  {algo:16s} {v['provider']:10s} {v['mib_per_sec']:8.1f} MiB/s", flush=True)
        profiles[label] = median_profile(samples)

    print("\n=== MEDIANS ===")
    print(f"{'algo':<18} {'native (provider)':>26} {'scalar (provider)':>26} {'delta':>8}")
    print("-" * 82)
    for algo in ALGOS:
        if algo not in profiles["native"] or algo not in profiles["scalar"]:
            continue
        n, s = profiles["native"][algo], profiles["scalar"][algo]
        pct = (n["median_mib_per_sec"] / s["median_mib_per_sec"] - 1) * 100
        print(f"{algo:<18} {n['median_mib_per_sec']:>10.1f} ({n['provider']:<10}) "
              f"{s['median_mib_per_sec']:>10.1f} ({s['provider']:<10}) {pct:>+7.1f}%")

    summary = {"cpuid": cpuids, **profiles}
    out_path = os.environ.get("SHA3_BENCH_JSON", "sha3-bench.json")
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\nwrote {out_path}")


if __name__ == "__main__":
    main()
