import json
from pathlib import Path


def test_correct_option_is_not_given_away_by_length():
    for f in sorted((Path(__file__).parent.parent / "data").glob("questions_konkur_*.json")):
        _check(f)


def _check(f):
    rows = json.loads(f.read_text(encoding="utf-8"))
    longest = 0
    for r in rows:
        sizes = [len(o) for o in r["options"]]
        right = sizes.pop(r["correct_option"] - 1)
        assert right <= max(sizes) + 2, r["id"]
        longest += right > max(sizes)
    assert longest <= len(rows) * 0.25
