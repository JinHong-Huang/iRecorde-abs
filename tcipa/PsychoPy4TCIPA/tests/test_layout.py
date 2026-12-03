import pytest

from tcipa_psychopy.layout import calculate_matrix_layout
from tcipa_psychopy.layout import response_button_positions
from math import dist


@pytest.mark.parametrize("rows,columns", [(4, 10), (10, 25)])
def test_layout_keeps_all_coordinates_inside_window(rows, columns):
    layout = calculate_matrix_layout((1440, 900), rows, columns)
    points = [layout.position(row, column) for row in range(rows) for column in range(columns)]
    assert len(points) == rows * columns
    assert all(-720 < x < 720 and -450 < y < 450 for x, y in points)


def test_layout_rejects_outside_cell():
    with pytest.raises(IndexError):
        calculate_matrix_layout((1440, 900), 4, 10).position(4, 0)


@pytest.mark.parametrize("arrangement", ["ROW", "TRIANGLE"])
def test_response_group_is_at_three_quarters_screen_width(arrangement):
    points = response_button_positions((1600, 1000), arrangement)
    assert sum(x for x, _ in points) / 3 == 400
    assert all(-800 < x - 85 < x + 85 < 800 and -500 < y - 27 < y + 27 < 500 for x, y in points)
    if arrangement == "TRIANGLE":
        assert [dist(points[i], points[(i + 1) % 3]) for i in range(3)] == pytest.approx([140] * 3)
        assert min(y - 40 for _, y in points) - (-500) == 30
        layout = calculate_matrix_layout((1290, 580), 10, 25)
        assert max(y + 40 for _, y in points) < -230 - 9.5
        assert -230 + 9.5 < -layout.top
    else:
        assert len({y for _, y in points}) == 1
