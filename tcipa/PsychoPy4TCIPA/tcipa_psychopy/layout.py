from dataclasses import dataclass
from math import sqrt


def response_button_positions(window_size: tuple[int, int], arrangement: str) -> tuple[tuple[float, float], ...]:
    """Return Ignore/Yes/No centers, with the group at 75% of screen width."""
    width, height = window_size
    center_x = width / 4  # PsychoPy's pixel origin is at the screen center.
    bottom_y = -height / 2 + 45
    if arrangement == "TRIANGLE":
        side = 140
        bottom_y = -height / 2 + 70  # 40 px radius plus 30 px bottom whitespace.
        return ((center_x, bottom_y + side * sqrt(3) / 2),
                (center_x - side / 2, bottom_y), (center_x + side / 2, bottom_y))
    if arrangement == "ROW":
        return tuple((center_x + offset, bottom_y) for offset in (-210, 0, 210))
    raise ValueError(f"Unknown button arrangement: {arrangement}")


@dataclass(frozen=True)
class MatrixLayout:
    rows: int
    columns: int
    cell_size: float
    left: float
    top: float

    def position(self, row: int, column: int) -> tuple[float, float]:
        if not 0 <= row < self.rows or not 0 <= column < self.columns:
            raise IndexError(f"cell ({row}, {column}) is outside {self.rows}x{self.columns}")
        return (self.left + (column + 0.5) * self.cell_size, self.top - (row + 0.5) * self.cell_size)


def calculate_matrix_layout(window_size: tuple[int, int], rows: int, columns: int, margin: int = 48) -> MatrixLayout:
    """Fit a matrix into the visible window while keeping cells square."""
    if rows <= 0 or columns <= 0:
        raise ValueError("rows and columns must be positive")
    width, height = window_size
    usable_width = width - 2 * margin
    usable_height = height - 2 * margin - 56
    if usable_width <= 0 or usable_height <= 0:
        raise ValueError("window is too small for the requested margin")
    cell_size = min(usable_width / columns, usable_height / rows)
    return MatrixLayout(rows, columns, cell_size, -(cell_size * columns) / 2, (cell_size * rows) / 2)
