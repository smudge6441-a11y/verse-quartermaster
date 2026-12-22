"""Record live telemetry and check it against what the data screen reads.

    python3 tests/check_telemetry.py [OUT.jsonl] [SECONDS]

Prints: connection state, every leaf field the game sent (with a sample value), and every value of
flight.snap() that stayed empty over the whole recording (what the data screen would show as missing)."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import flight      # noqa: E402
import game_live   # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "telemetry-check.jsonl"
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 30
live = game_live.Live()
live.frame()
for _ in range(30):              # up to 15 s to connect
    if live.state()["connected"] and live.frame():
        break
    time.sleep(0.5)
print("state:", live.state())
if not live.frame():
    sys.exit("no frames: telemetry isn't reaching us")


def plain(x):
    """A frame as plain JSON (enums and messages as the decoder gives them)."""
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def leaves(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from leaves(v, f"{path}.{k}" if path else k)
    elif isinstance(x, list):
        if x and isinstance(x[0], dict):
            for i, v in enumerate(x[:2]):
                yield from leaves(v, f"{path}[{i}]")
        else:
            yield path, x
    else:
        yield path, x


seen, snaps, frames, t0, last = {}, [], 0, time.time(), None
with open(out, "w") as f:
    while time.time() - t0 < secs:
        fr = live.frame()
        if fr is not None and fr is not last:
            last = fr
            p = plain(fr)
            f.write(json.dumps({"t": round(time.time() - t0, 2), **p}) + "\n")
            frames += 1
            for k, v in leaves(p):
                if v not in (None, "", [], {}) and k not in seen:
                    seen[k] = v
            snaps.append(flight.snap(fr))
        time.sleep(0.25)
print(f"{frames} frames in {secs:.0f} s -> {out}")

print("\n--- fields the game sent (first non-empty value) ---")
for k in sorted(seen):
    print(f"  {k} = {json.dumps(seen[k])[:80]}")


def empty(v):
    return v in (None, "", [], {}) or v == "UNSPECIFIED"


print("\n--- data screen values empty in every frame ---")
keys = set()
for s in snaps:
    for part, d in (s or {}).items():
        if isinstance(d, dict):
            keys.update((part, k) for k in d)
missing = [f"{part}.{k}" for part, k in sorted(keys)
           if all(empty(((s or {}).get(part) or {}).get(k)) for s in snaps)]
# A part that never came at all (ship while on foot the whole time) has no fields to list above
missing += [f"{part} (whole section)" for part in ("ship",)
            if not any(isinstance((s or {}).get(part), dict) for s in snaps)]
print("  " + ("\n  ".join(missing) if missing else "(none)"))
print("\nsnap parts present:", sorted({p for s in snaps for p, d in (s or {}).items() if d}))
