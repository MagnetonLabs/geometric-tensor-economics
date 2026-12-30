"""Validate the full output of the project's #print axioms commands."""

import re
import sys
from pathlib import Path


def check(output, expected):
    if not expected:
        raise ValueError("No selected theorems")
    seen = set()
    for line in output.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(
            r"'([^']+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)",
            line.strip(),
        )
        if not match:
            raise ValueError(f"Unrecognized audit line {line!r}")
        theorem, axioms = match.groups()
        if theorem in seen:
            raise ValueError(f"Repeated theorem {theorem}")
        seen.add(theorem)
        names = {name.strip() for name in axioms.split(",")} if axioms else set()
        unknown = names - {"propext", "Classical.choice", "Quot.sound"}
        if unknown:
            raise ValueError(f"{theorem} depends on {unknown}")
    if seen != expected:
        raise ValueError(f"Unexpected or missing theorems {seen ^ expected}")
    return len(seen)


if __name__ == "__main__":
    selected = {
        name
        for p in Path(__file__).parent.glob("*Audit.lean")
        for name in re.findall(r"^#print axioms (\S+)", p.read_text(), re.M)
    }
    print(f"Checked {check(sys.stdin.read(), selected)} declarations")
