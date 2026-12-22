import random

import pytest

from onus import numbers
from onus.evidence import Evidence

UNITS = ["{}", "${}", "{}%", "${}M", "{} million", "{}x", "{} months", "Q{} 2024", "two thirds", "20{}", "three"]


def _text(rng, n):
    return "\n\n".join(" and ".join(rng.choice(UNITS).format(rng.randint(10, 40)) for _ in range(3)) + "."
                       for _ in range(n))


def _by_scan(evidence, q):
    return [(p, e) for p in evidence.passages for e in p.quantities if q.matches(e)]


@pytest.mark.parametrize("seed", range(5))
def test_the_index_finds_what_a_scan_of_every_quantity_finds_in_the_same_order(seed):
    rng = random.Random(seed)
    evidence = Evidence()
    evidence.add("facts.md", _text(rng, 80))
    evidence.add("deck.pptx:slide 1 (chart 1)", "Riders: 24\nRiders: 0.31\nRiders: 17", plain=True, unit="$M")
    claims = numbers.find(_text(rng, 40)) + numbers.find("Trips: 0.24\nTrips: 31", plain=True)
    claims += numbers.find("Fares | 24 | $31 | 17", unit="$ million", cells=True)
    assert claims
    for q in claims:
        assert list(evidence.stating(q)) == _by_scan(evidence, q)


def test_the_index_finds_derived_values_and_sees_evidence_added_later():
    evidence = Evidence()
    evidence.add("a.md", "Backlog is 1.4x, down from 2.1x.")
    [claim] = numbers.find("33%")
    assert [d.raw for _, _, d in evidence.deriving(claim)] == ["1.4x vs 2.1x"]
    assert not list(evidence.stating(claim))
    evidence.add("b.md", "Backlog fell 33%.")
    assert [p.source for p, _ in evidence.stating(claim)] == ["b.md"]


def test_a_number_too_long_for_a_float_hides_no_other():
    evidence = Evidence()
    evidence.add("notes.md", f"The key has 2048 bits, exponent 65537, 2 primes and modulus {'7' * 617}.\n\n"
                             "Payroll rose to $75M from $96M.\n\nRent rose to $89M from $27M.\n")
    [q] = numbers.find("Rent grew 230%.")
    assert any(True for _ in evidence.deriving(q))
