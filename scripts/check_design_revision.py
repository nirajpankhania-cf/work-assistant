"""Check the three design documents and the two diagrams against each other. Standard library only.

  python scripts/check_design_revision.py [--self-test]

Passes when:
  1. docs/DECISIONS.md is append-only: entries D-01 to D-12 read exactly as they did before the
     client meeting of 2026-12-15, apart from an added "Superseded" or "Confirmed" line;
  2. the reversed entries (D-03, D-06, D-10) carry a "Superseded" line that names a later entry;
  3. the index table and the entry headings list the same decisions, and every new entry says
     what was chosen, why, and what it costs;
  4. every decision (D-nn) and section (§n) that ARCHITECTURE.md or EDGE_CASES.md cites exists;
  5. every model call (M1, M2, ...) and external dependency (X1, X2, ...) that ARCHITECTURE.md
     lists has a row in the fallback table of EDGE_CASES.md with a fallback and an end state,
     and that table has no row for an ID the architecture does not list;
  6. architecture.html and flow.html name the revised parts and no longer state superseded choices.

This is a consistency check. It does not prove the design is right. --self-test plants one
defect per rule in memory and passes only if every one is caught.
"""
import hashlib
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "arch": ROOT / "docs" / "ARCHITECTURE.md",
    "dec": ROOT / "docs" / "DECISIONS.md",
    "edge": ROOT / "docs" / "EDGE_CASES.md",
    "arch_html": ROOT / "architecture.html",
    "flow_html": ROOT / "flow.html",
}

# sha256 of each entry as it stood on 2026-12-14, with marker lines removed (see entry_hash).
BASELINE = {
    "D-01": "1b46f7dd927064ee",
    "D-02": "262dcdc4def4a827",
    "D-03": "855529e9f9ba7d1d",
    "D-04": "d5db6218598107e1",
    "D-05": "18326539bb29332c",
    "D-06": "0bb741e51b9aea40",
    "D-07": "ea6ef8b3fbfe2553",
    "D-08": "9fc58661b6547e22",
    "D-09": "4d2201eee5bfdb75",
    "D-10": "d83794a46b68b77e",
    "D-11": "c80de5f9f80ea6b4",
    "D-12": "8b968fdfc513b243",
}
MARKER = re.compile(r"^- \*\*(Superseded( in part)? by|Confirmed by):\*\*")
REVERSED = ["D-03", "D-06", "D-10"]

# A superseded choice stated as current. Matched on visible text, case-insensitive.
STALE_HTML = [
    "plain state machine",
    "no agent framework",
    "template message",
    "message to the employee are templates",
    "one json-lines trace per request:",
    "template message: what happened",
    "no model. takes a confirmeddraft only",
]
REQUIRED_HTML = ["LangGraph", "Phoenix", "OpenTelemetry", "fact sheet", "sealed", "fallback", "plug-in"]


def entries(text):
    """Map D-nn to its block: from its heading to the next heading or rule."""
    out = {}
    for m in re.finditer(r"^## (D-\d\d) .*?(?=^## |^---\s*$|\Z)", text, flags=re.M | re.S):
        out[m.group(1)] = m.group(0)
    return out


def entry_hash(block):
    lines = [l.rstrip() for l in block.strip().splitlines() if not MARKER.match(l)]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def visible(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def first_cells(text, pattern):
    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(pattern, cells[0]):
            rows[cells[0]] = cells
    return rows


def check(t):
    problems = []
    dec = entries(t["dec"])

    for did, want in BASELINE.items():
        if did not in dec:
            problems.append(f"{did} is missing from DECISIONS.md")
        elif entry_hash(dec[did]) != want:
            problems.append(f"{did} was rewritten; old entries may only gain a Superseded or Confirmed line")
    for did in REVERSED:
        m = re.search(r"^- \*\*Superseded( in part)? by:\*\* .*?(D-\d\d)", dec.get(did, ""), flags=re.M)
        if not m:
            problems.append(f"{did} was reversed by the client and has no 'Superseded by' line")
        elif m.group(2) not in dec or m.group(2) <= did:
            problems.append(f"{did} is superseded by {m.group(2)}, which is not a later entry")

    index = set(first_cells(t["dec"], r"D-\d\d"))
    if index != set(dec):
        problems.append(f"index table and entry headings differ: {sorted(index ^ set(dec))}")
    numbers = sorted(int(d[2:]) for d in dec)
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append(f"decision numbers are not contiguous: {numbers}")
    for did, block in dec.items():
        if did not in BASELINE:
            for field in ("Chose", "Why", "Cost"):
                if f"**{field}:**" not in block:
                    problems.append(f"{did} has no '{field}' line")

    sections = set(re.findall(r"^#{2,3}\s+(\d+(?:\.\d+)?)[. ]", t["arch"], flags=re.M))
    for name in ("arch", "edge"):
        for did in sorted(set(re.findall(r"\bD-\d\d\b", t[name]))):
            if did not in dec:
                problems.append(f"{FILES[name].name} cites {did}, which is not in DECISIONS.md")
    for ref in sorted(set(re.findall(r"§\s*(\d+(?:\.\d+)?)", t["edge"]))):
        if ref not in sections:
            problems.append(f"EDGE_CASES.md points at §{ref}, which is not a heading in ARCHITECTURE.md")

    listed = first_cells(t["arch"], r"[MX]\d+")
    covered = first_cells(t["edge"], r"[MX]\d+")
    if len(listed) < 20:
        problems.append(f"ARCHITECTURE.md lists only {len(listed)} model calls and dependencies; the inventory is missing")
    for fid in sorted(set(listed) - set(covered), key=lambda s: (s[0], int(s[1:]))):
        problems.append(f"{fid} ({listed[fid][1]}) has no row in the fallback table of EDGE_CASES.md")
    for fid in sorted(set(covered) - set(listed)):
        problems.append(f"fallback table has a row for {fid}, which ARCHITECTURE.md does not list")
    for fid, cells in covered.items():
        if len(cells) < 5 or any(len(c) < 8 for c in cells[2:5]):
            problems.append(f"fallback row {fid} needs a failure, a fallback and an end state")

    for name in ("arch_html", "flow_html"):
        text = visible(t[name])
        low = text.lower()
        for phrase in STALE_HTML:
            if phrase in low:
                problems.append(f"{FILES[name].name} still states a superseded choice: '{phrase}'")
        for term in REQUIRED_HTML:
            if term.lower() not in low:
                problems.append(f"{FILES[name].name} does not mention '{term}'")

    summary = (f"\n{len(dec)} decisions ({len(BASELINE)} unchanged since 2026-12-14); "
               f"{len(listed)} model calls and dependencies, {len(set(listed) & set(covered))} with a fallback row; "
               f"{len(problems)} problems")
    return problems, summary


def self_test(t):
    """One planted defect per rule: (document, find, replace). Each must make the check fail."""
    plants = {
        "rewrite an old entry": ("dec", "- **Replaced:** LangGraph.", "- **Replaced:** nothing."),
        "drop a superseded line": ("dec", "- **Superseded by:** ", "- **Was superseded by:** "),
        "drop an index row": ("dec", "| D-07 |", "| D-7 |"),
        "cite a missing decision": ("arch", "D-14", "D-94"),
        "point at a missing section": ("edge", "§5.7", "§5.77"),
        "drop a fallback row": ("edge", "| M12 |", "| N12 |"),
        "empty a fallback": ("edge", re.search(r"^\| X6 \|.*$", t["edge"], flags=re.M).group(0), "| X6 | Write routes | - | - | - |"),
        "leave a superseded claim in a diagram": ("arch_html", "LangGraph", "plain state machine"),
        "drop a revised part from a diagram": ("flow_html", "Phoenix", "the viewer"),
    }
    missed = 0
    for name, (doc, find, repl) in plants.items():
        assert find in t[doc], f"self-test anchor missing in {FILES[doc].name}: {find[:40]}"
        caught = bool(check({**t, doc: t[doc].replace(find, repl)})[0])
        missed += not caught
        print(f"{'caught' if caught else 'MISSED'}  {name}")
    return 1 if missed else 0


def main():
    t = {k: p.read_text(encoding="utf-8") for k, p in FILES.items()}
    if "--self-test" in sys.argv:
        return self_test(t)
    problems, summary = check(t)
    for p in problems:
        print("FAIL ", p)
    print(summary)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
