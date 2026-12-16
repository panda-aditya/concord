"""Receipt keys, edit distance and the bounded subset-sum search."""

import itertools
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from concord.match.keys import deletion_variants, receipt_keys, within_one_edit
from concord.match.subset import find_subsets


@pytest.mark.parametrize(
    ("receipt", "expected"),
    [
        ("INV-000123", ("INV123", "123")),
        ("inv000123", ("INV123", "123")),
        ("INV-123", ("INV123", "123")),
        ("000123", ("123", "123")),
        ("INV-0000", ("INV0", "0")),
        ("A1B2", ("A1B2", "A1B2")),
    ],
)
def test_receipt_keys(receipt: str, expected: tuple[str, str]) -> None:
    assert receipt_keys(receipt) == expected


@pytest.mark.parametrize(
    ("a", "b", "near"),
    [
        ("12345", "12345", True),
        ("12345", "12355", True),  # substitution
        ("12345", "12435", True),  # adjacent transposition
        ("12345", "1245", True),  # deletion
        ("1245", "12345", True),  # insertion
        ("12345", "54321", False),
        ("12345", "13254", False),  # two transpositions
        ("12345", "123", False),
        ("", "1", True),
    ],
)
def test_within_one_edit(a: str, b: str, near: bool) -> None:
    assert within_one_edit(a, b) is near


alphabet = st.text(alphabet="AB12", min_size=0, max_size=8)


@settings(max_examples=300)
@given(a=alphabet, b=alphabet)
def test_near_strings_share_a_deletion_variant(a: str, b: str) -> None:
    """The index relies on this: anything within one edit shares a deletion variant."""
    if within_one_edit(a, b):
        assert set(deletion_variants(a)) & set(deletion_variants(b))


def test_subsets_exact_and_ambiguous() -> None:
    items = [("a", 100), ("b", 200), ("c", 300)]
    assert find_subsets(300, items).solutions == (("a", "b"), ("c",))
    assert find_subsets(300, items, min_size=2).solutions == (("a", "b"),)
    assert find_subsets(600, items).solutions == (("a", "b", "c"),)
    assert find_subsets(50, items).solutions == ()
    assert find_subsets(600, items, max_size=2).solutions == ()


def test_subsets_with_slack_find_short_credits() -> None:
    items = [("a", 10_000), ("b", 20_000)]
    # A credit of 29,600 is 400 short of a+b; search 29,601..30,100.
    assert find_subsets(29_601, items, slack=499).solutions == (("a", "b"),)


def test_subset_caps_mark_the_search_incomplete() -> None:
    items = [(f"s{i}", 100) for i in range(12)]
    capped = find_subsets(200, items, max_solutions=3)
    assert len(capped.solutions) == 3
    assert not capped.complete
    tiny = find_subsets(1_200, items, max_size=12, max_nodes=5)
    assert not tiny.complete


def test_subset_rejects_non_positive_amounts() -> None:
    with pytest.raises(ValueError, match="positive"):
        find_subsets(100, [("a", 0)])


@settings(max_examples=150, deadline=None)
@given(
    amounts=st.lists(st.integers(min_value=1, max_value=60), min_size=0, max_size=9),
    target=st.integers(min_value=1, max_value=200),
    seed=st.integers(min_value=0, max_value=1000),
)
def test_subsets_match_brute_force_in_any_order(amounts: list[int], target: int, seed: int) -> None:
    items = [(f"s{i}", a) for i, a in enumerate(amounts)]
    expected = sorted(
        tuple(sorted(i for i, _ in combo))
        for k in range(1, len(items) + 1)
        for combo in itertools.combinations(items, k)
        if sum(a for _, a in combo) == target
    )
    shuffled = list(items)
    random.Random(seed).shuffle(shuffled)
    found = find_subsets(target, shuffled, max_size=9, max_solutions=10_000, max_nodes=10**7)
    assert found.complete
    assert list(found.solutions) == expected


def test_size_cap_marks_the_search_incomplete() -> None:
    items = [("big", 700), *((f"s{i}", 100) for i in range(7))]
    capped = find_subsets(700, items, max_size=6)
    assert capped.solutions == (("big",),)
    assert not capped.complete
    assert find_subsets(700, items, max_size=7).complete


def test_size_cap_with_slack_marks_the_search_incomplete() -> None:
    """(a, b) is in range at the cap, but (a, b, c) would be too."""
    items = [("a", 50), ("b", 50), ("c", 1)]
    capped = find_subsets(100, items, max_size=2, slack=5)
    assert not capped.complete
    assert find_subsets(100, items, max_size=3, slack=5).solutions == (("a", "b"), ("a", "b", "c"))
