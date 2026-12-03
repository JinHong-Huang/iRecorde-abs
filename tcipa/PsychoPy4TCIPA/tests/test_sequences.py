import random

import pytest

from tcipa_psychopy.sequences import SequenceGenerationError, generate_simulator_sequence, read_examine_sequence


@pytest.mark.parametrize("figure_count", [3, 4, 5, 6, 7, 8])
def test_simulator_sequence_is_seed_reproducible_and_mapped(figure_count):
    first = generate_simulator_sequence(figure_count, 120, random.Random(123))
    second = generate_simulator_sequence(figure_count, 120, random.Random(123))
    assert first == second
    assert len(first) == 120
    assert set(first) <= set(range(figure_count)) | {8, 9}


def test_examine_sequence_filters_unavailable_normal_symbols(tmp_path):
    table = tmp_path / "symbols.txt"
    table.write_text("0 1 4 7 8 9 2", encoding="utf-8")
    assert read_examine_sequence(table, 4, 5) == (0, 1, 8, 9, 2)


def test_examine_sequence_rejects_short_table(tmp_path):
    table = tmp_path / "symbols.txt"
    table.write_text("0 1", encoding="utf-8")
    with pytest.raises(SequenceGenerationError, match="required"):
        read_examine_sequence(table, 4, 3)
