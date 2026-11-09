from __future__ import annotations

from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build_business_splits import assignment_score, search_assignment, template_key


def test_template_key_normalizes_dates_numbers_and_accents():
    assert template_key("Doanh thu ngày 05/11/2026 là 1.200?") == template_key(
        "Doanh thu ngay 06/12/2025 la 999?"
    )


def test_search_assignment_is_deterministic_and_disjoint():
    features = {
        f"biz_{i}": Counter({
            "questions": 10 + i,
            "schema_files": 1 + i % 3,
            "type:number": 8 + i,
            "type:table": 1 if i % 2 else 2,
            "category:revenue": 5 + i,
        })
        for i in range(10)
    }
    sizes = {"train": 6, "validation": 2, "test": 2}
    first, first_score = search_assignment(features, sizes, seed=17, trials=100)
    second, second_score = search_assignment(features, sizes, seed=17, trials=100)
    assert first == second
    assert first_score == second_score
    flattened = [business for values in first.values() for business in values]
    assert len(flattened) == len(set(flattened)) == 10
    assert {name: len(values) for name, values in first.items()} == sizes
    assert assignment_score(first, features, {"train": .6, "validation": .2, "test": .2}) == first_score
