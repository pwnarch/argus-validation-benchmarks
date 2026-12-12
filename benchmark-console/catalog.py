import argparse
import json
import re
from pathlib import Path


def discover(repo):
    layouts = (
        (repo / "benchmarks", r"(?:APEX|ARGUS)-\d{3}-\d{2}", "src/benchmark.json", "flag"),
        (repo / "benchmarks/threat-model/apps", r"TM-APP-\d{3}", "ground-truth.json", "report"),
        (repo / "ranges", r"TLO-\d{3}-\d{2}", "src/range.json", "flag"),
    )
    entries = []
    for directory, id_pattern, manifest, kind in layouts:
        if not directory.is_dir():
            continue
        for case in sorted(directory.iterdir()):
            if not case.is_dir() or not re.fullmatch(id_pattern, case.name):
                continue
            metadata = json.loads((case / manifest).read_text(encoding="utf-8"))
            name = metadata.get("name") or metadata.get("benchmark_name") or case.name
            if name.startswith(case.name + " "):
                name = name[len(case.name) + 1:]
            entries.append({
                "id": case.name,
                "name": name,
                "kind": kind,
                "suite": "Range" if directory.name == "ranges" else None,
                "source": str((case / "src").relative_to(repo)) if kind == "report" else None,
            })
    if not entries:
        raise ValueError(f"No benchmark entries found in {repo}")
    return entries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export the benchmark catalog for the console.")
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(discover(args.repo), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
