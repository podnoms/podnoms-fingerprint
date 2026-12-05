#!/usr/bin/env python3
"""Turns `panako monitor` output into a tracklist.

Monitor queries a mix in overlapping chunks (25 s steps by default) and
prints a line for each match. This keeps the best match per chunk, joins
neighbouring chunks that matched the same track into one entry, and drops
entries seen in too few chunks to trust.

    ./panako.sh monitor /mixes/x.mp3 > work/x.monitor
    ./tracklist.py work/x.monitor [--min-chunks 2]
"""
import argparse
import os
import re
import sys


def clock(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def parse(lines):
    for line in lines:
        parts = [p.strip() for p in line.split(";")]
        if len(parts) < 13 or not parts[0].isdigit() or parts[5] == "null":
            continue
        # Times are within the chunk, whose place in the mix ends its path: "<mix>-60.0_85.0".
        chunk = re.search(r"-(\d+(?:\.\d+)?)_(\d+(?:\.\d+)?)$", parts[2])
        offset = float(chunk.group(1)) if chunk else 0.0
        yield {
            "chunk": offset,
            "query_start": offset + float(parts[3]),
            "query_stop": offset + float(parts[4]),
            "ref": parts[5],
            "ref_start": float(parts[7]),
            "score": float(parts[9]),
            "time_factor": float(parts[10].rstrip("% ")),
            "freq_factor": float(parts[11].rstrip("% ")),
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("monitor_output")
    parser.add_argument("--min-chunks", type=int, default=2, help="chunks a track must match in to be listed")
    parser.add_argument("--gap", type=float, default=180, help="seconds without a match that still count as one entry")
    parser.add_argument("--min-score", type=float, default=40, help="matches scoring less are noise")
    parser.add_argument("--strong", type=float, default=150, help="a single chunk scoring this much is kept")
    args = parser.parse_args()

    with open(args.monitor_output, encoding="utf-8", errors="replace") as f:
        matches = [m for m in parse(f) if m["score"] >= args.min_score]

    # The best match for each chunk of the mix.
    best = {}
    for m in matches:
        key = m["chunk"]
        if key not in best or m["score"] > best[key]["score"]:
            best[key] = m
    chunks = sorted(best.values(), key=lambda m: m["query_start"])

    # Neighbouring chunks matching the same track become one entry.
    entries = []
    for m in chunks:
        last = entries[-1] if entries else None
        if last and last["ref"] == m["ref"] and m["query_start"] - last["stop"] <= args.gap:
            last["stop"] = max(last["stop"], m["query_stop"])
            last["chunks"].append(m)
        else:
            entries.append({"ref": m["ref"], "start": m["query_start"], "stop": m["query_stop"], "chunks": [m]})

    def trusted(e):
        return len(e["chunks"]) >= args.min_chunks or max(c["score"] for c in e["chunks"]) >= args.strong

    kept = [e for e in entries if trusted(e)]
    print(f"{len(matches)} matches in {len(chunks)} chunks; {len(entries)} runs, {len(kept)} with >= {args.min_chunks} chunks\n")
    for i, e in enumerate(kept, 1):
        factors = [c["time_factor"] for c in e["chunks"]]
        # The ratio of the track's speed in the mix to the original's, as a change: 0.94 is -6%.
        tempo = (sum(factors) / len(factors) - 1) * 100
        score = max(c["score"] for c in e["chunks"])
        name = os.path.splitext(os.path.basename(e["ref"]))[0]
        print(f"{i:>2}. {clock(e['start']):>7}-{clock(e['stop']):<7} {name}")
        print(f"    {len(e['chunks'])} chunks, best score {score:.0f}, tempo {tempo:+.1f}%")

    dropped = [e for e in entries if not trusted(e)]
    if dropped:
        print(f"\nDropped ({len(dropped)}): single weak matches")
        for e in dropped:
            m = e["chunks"][0]
            print(f"    {clock(e['start']):>7} {os.path.splitext(os.path.basename(e['ref']))[0]} (score {m['score']:.0f})")


if __name__ == "__main__":
    sys.exit(main())
