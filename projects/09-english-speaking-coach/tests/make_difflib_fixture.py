"""Regenerate tests/fixtures/difflib_parity.json from Python's difflib.

The course specification defines pronunciation scoring with
difflib.SequenceMatcher. The browser port must give identical ratios and
unmatched target words. Run from the project directory:

    python tests/make_difflib_fixture.py
"""
from difflib import SequenceMatcher
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
SEED = HERE.parent / "src" / "data" / "seed_items.json"


def normalize(text: str) -> list[str]:
    """Lowercase, replace punctuation except apostrophes, split on whitespace."""
    return [w for w in re.split(r"\s+", re.sub(r"[^\w\s']", " ", text.lower(), flags=re.ASCII)) if w]


def missed(want: list[str], got: list[str]) -> list[str]:
    """Return target words outside SequenceMatcher's matching blocks."""
    out, i = [], 0
    for block in SequenceMatcher(None, want, got, autojunk=False).get_matching_blocks():
        out.extend(want[i:block.a])
        i = block.a + block.size
    return out


def variants(sentence: str) -> list[str]:
    """Deterministic edits: drops, swaps, reversal, duplication and substitutions."""
    words = sentence.split()
    out = [sentence, " ".join(words[1:]), " ".join(words[:-1]), " ".join(reversed(words))]
    if len(words) > 2:
        out.append(" ".join(words[:1] + words[2:]))
        swapped = words[:]
        swapped[0], swapped[1] = swapped[1], swapped[0]
        out.append(" ".join(swapped))
    out.append(" ".join(words + words[-1:]))
    out.append(" ".join(w if i % 2 else "uh" for i, w in enumerate(words)))
    return out


def main() -> None:
    """Write ratio and missed-word expectations for hand-written and seed-derived pairs."""
    pairs = [
        ("I would like a latte please", "I want like a lot please"),
        ("I'd like a latte, please.", "i'd like a latte please"),
        ("I'd like a latte, please.", "I would like a latte please"),
        ("Could we have the bill, please?", ""),
        ("a b a b a", "b a b a b"),
        ("the cat the dog the cat", "the dog the cat the dog"),
        ("one two three four five", "five four three two one"),
        ("to be or not to be", "two bee or knot two be"),
    ]
    items = json.loads(SEED.read_text(encoding="utf-8"))
    for item in items[::6]:
        pairs.extend((item["example"], heard) for heard in variants(item["example"]))
    cases = []
    for target, heard in pairs:
        want, got = normalize(target), normalize(heard)
        ratio = SequenceMatcher(None, want, got, autojunk=False).ratio() if (want or got) else 1.0
        cases.append({"target": target, "heard": heard, "ratio": ratio, "missed": missed(want, got)})
    out = HERE / "fixtures" / "difflib_parity.json"
    out.parent.mkdir(exist_ok=True)
    text = json.dumps({"generator": "tests/make_difflib_fixture.py", "cases": cases}, ensure_ascii=False, indent=2)
    out.write_bytes((text + "\n").replace("\n", "\r\n").encode("utf-8"))
    print(f"wrote {len(cases)} cases to {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
