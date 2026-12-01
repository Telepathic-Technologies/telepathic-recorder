#!/usr/bin/env python3
"""Compute the change tier of a diff from .telepathic/change-policy.yml.

effective_tier = max(declared, computed)  -- escalation only, never de-escalation.

Exit codes:
  0  tier computed and printed
  2  policy violation (the map and the paths it governs changed together)
  3  policy file missing or malformed

See Telepathic-Knowledge/process/change-tiers.md.
"""
from __future__ import annotations
import argparse, fnmatch, sys
from pathlib import Path

POLICY = Path(".telepathic/change-policy.yml")


def load_policy():
    try:
        import yaml
    except ImportError:
        print("PyYAML is required to compute change tiers", file=sys.stderr)
        raise SystemExit(3)
    if not POLICY.is_file():
        print(f"missing {POLICY}", file=sys.stderr)
        raise SystemExit(3)
    data = yaml.safe_load(POLICY.read_text()) or {}
    if "rules" not in data:
        print(f"{POLICY} has no 'rules' key", file=sys.stderr)
        raise SystemExit(3)
    return data


def matches(path: str, pattern: str) -> bool:
    # fnmatch treats '*' as crossing '/', which is what we want for '**' globs.
    # Anchor non-glob prefixes so "configs/hardware/**" does not match elsewhere.
    return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, pattern.rstrip("/") + "/*")


def compute(entries, policy):
    """Return (tier, [(path, tier, reason), ...]) -- tier 1 is strictest.

    A rule may set `tier_on_add`, applied when the file is newly added rather
    than modified. Creating a new knowledge-base page is not the same act as
    rewriting an existing canonical one, and the tiers should not pretend it is.
    """
    default = int(policy.get("default_tier", 3))
    hits, tier = [], default
    for status, p in entries:
        added = status.startswith("A")
        best, reason = default, None
        for rule in policy["rules"]:
            rt = int(rule.get("tier_on_add", rule["tier"])) if added else int(rule["tier"])
            for pat in rule.get("paths", []):
                if matches(p, pat) and rt < best:
                    best = rt
                    reason = rule.get("reason")
                    if added and "tier_on_add" in rule:
                        reason = (reason or "") + " (relaxed: new file, not a rewrite)"
        if best < default:
            hits.append((p, best, reason))
        tier = min(tier, best)
    return tier, hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--declared", type=int, default=3)
    ap.add_argument("--paths-from", type=Path, required=True,
                    help="file with one changed path per line")
    args = ap.parse_args()

    # --name-status emits two paths for renames/copies. Score both with the
    # original status: neither is eligible for the new-file relaxation.
    entries = []
    for line in args.paths_from.read_text().splitlines():
        if not line.strip():
            continue
        status, *paths = line.split("\t")
        if paths:
            entries.extend((status, path) for path in paths)
        else:
            entries.append(("M", status))  # bare path
    paths = [p for _, p in entries]
    policy = load_policy()
    computed, hits = compute(entries, policy)

    # Closed loophole: the map may not be RELAXED in the same change it governs.
    # Adding it for the first time is exempt -- there is no prior map to relax,
    # so a bootstrap commit is not the abuse this guard is aimed at.
    policy_status = next((st for st, p in entries if p == str(POLICY)), None)
    modified_policy = policy_status is not None and not policy_status.startswith("A")
    if modified_policy and len(paths) > 1:
        print(f"POLICY VIOLATION: {POLICY} changed alongside {len(paths)-1} other "
              f"path(s). Move the policy change to its own PR.", file=sys.stderr)
        return 2

    effective = min(args.declared, computed)  # numerically lower == stricter
    print(f"declared={args.declared} computed={computed} effective={effective}")
    for p, t, reason in sorted(hits, key=lambda h: h[1]):
        print(f"  T{t}  {p}" + (f"\n        {reason.strip()}" if reason else ""))
    if effective < args.declared:
        print(f"\nESCALATED to T{effective}: the paths touched require it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
