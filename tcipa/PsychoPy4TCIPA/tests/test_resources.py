from tcipa_psychopy.paths import FIGURE_DIR, PROJECT_ROOT, SYMBOL_TYPES, figure_path
from tcipa_psychopy.preflight import check_resources


def test_all_week_one_resources_exist_and_are_nonempty():
    assert check_resources() == []


def test_figure_directory_is_bundled_inside_psychopy_project():
    assert FIGURE_DIR == PROJECT_ROOT / "figure"
    for kind in SYMBOL_TYPES:
        for symbol_id in range(10):
            assert figure_path(kind, symbol_id).is_relative_to(FIGURE_DIR)
