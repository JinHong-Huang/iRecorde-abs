from __future__ import annotations

import argparse
import json
import random
from datetime import datetime
from pathlib import Path

from .config import PocConfig
from .keyboard_input import create_keyboard_input
from .layout import calculate_matrix_layout
from .paths import DATA_DIR, SYMBOL_TYPES, figure_path
from .preflight import PreflightResult, check_environment


KEY_TO_DECISION = {"j": "I", "k": "Y", "l": "N"}


class MatrixPoc:
    """Window-mode display PoC; it intentionally owns no experiment business logic."""

    def __init__(self, config: PocConfig, preflight: PreflightResult):
        config.validate()
        from psychopy import core, visual
        from PIL import Image

        self.config = config
        self.preflight = preflight
        self.core = core
        self.visual = visual
        self.window = visual.Window(size=(1440, 900), fullscr=False, units="pix", color="white")
        self.keyboard = create_keyboard_input()
        self.layout = calculate_matrix_layout(tuple(self.window.size), config.rows, config.columns)
        self.images = {
            (kind, symbol_id): Image.open(figure_path(kind, symbol_id)).convert("RGBA").copy()
            for kind in SYMBOL_TYPES for symbol_id in range(10)
        }
        self.cells = self._create_cells()
        self.row_highlight = visual.Rect(
            self.window, width=self.layout.cell_size * config.columns, height=self.layout.cell_size,
            lineColor="#4da3ff", lineWidth=2, fillColor=None, units="pix"
        )
        self.highlight = visual.Rect(self.window, width=self.layout.cell_size, height=self.layout.cell_size,
                                     lineColor="#ff3b30", lineWidth=max(2, int(self.layout.cell_size / 16)),
                                     fillColor=None, units="pix")
        self.status = visual.TextStim(self.window, pos=(0, -self.window.size[1] / 2 + 24), height=20,
                                      color="black", units="pix")
        self.random = random.Random(config.seed)
        self.page = 0
        self.index = 0
        self.response_count = 0
        self.events: list[dict[str, object]] = []
        self.window.recordFrameIntervals = True

    def _create_cells(self):
        initial_image = self.images[(self.config.symbol_type, 0)]
        return [
            self.visual.ImageStim(self.window, image=initial_image, pos=self.layout.position(row, column),
                                  size=(self.layout.cell_size * 0.86, self.layout.cell_size * 0.86), units="pix",
                                  interpolate=True)
            for row in range(self.config.rows) for column in range(self.config.columns)
        ]

    def _new_page(self) -> None:
        for stimulus in self.cells:
            stimulus.image = self.images[(self.config.symbol_type, self.random.randrange(10))]
        self.page += 1
        self.index = 0

    def _draw(self) -> None:
        for stimulus in self.cells:
            stimulus.draw()
        row, column = divmod(self.index, self.config.columns)
        self.row_highlight.pos = (0, self.layout.position(row, 0)[1])
        self.row_highlight.draw()
        self.highlight.pos = self.layout.position(row, column)
        self.highlight.draw()
        self.status.text = (f"Page {self.page}   Cell {self.index + 1}/{len(self.cells)}   "
                            f"responses {self.response_count}   J=Ignore  K=Yes  L=No  Esc=exit")
        self.status.draw()

    def _flip_for_response(self) -> float:
        self._draw()
        self.keyboard.reset_on_flip(self.window)
        return self.window.flip()

    def run(self) -> Path:
        self._new_page()
        presented_at = self._flip_for_response()
        try:
            while True:
                keys = self.keyboard.get_keys([*KEY_TO_DECISION, "escape"])
                if not keys:
                    self.core.wait(0.001, hogCPUperiod=0.001)
                    continue
                for key in keys:
                    if key.name == "escape":
                        return self._write_report("aborted")
                    self.response_count += 1
                    self.events.append({"page": self.page, "cell_index": self.index, "key": key.name,
                                        "decision": KEY_TO_DECISION[key.name], "flip_to_key_rt_seconds": key.rt,
                                        "stimulus_flip_timestamp": presented_at})
                    self.index += 1
                    if self.index == len(self.cells):
                        self._new_page()
                    presented_at = self._flip_for_response()
        finally:
            self.window.close()

    def _write_report(self, status: str) -> Path:
        intervals = list(self.window.frameIntervals)
        refresh_hz = self.window.getActualFrameRate(nIdentical=20, nMaxFrames=200)
        threshold = 1.5 / refresh_hz if refresh_hz else None
        report = {
            "status": status,
            "created_at": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "python_version": self.preflight.python_version,
            "psychopy_version": self.preflight.psychopy_version,
            "window_size_pixels": list(map(int, self.window.size)),
            "requested_matrix": {"rows": self.config.rows, "columns": self.config.columns},
            "actual_refresh_hz": refresh_hz,
            "frame_interval_seconds": {"count": len(intervals),
                                        "mean": sum(intervals) / len(intervals) if intervals else None,
                                        "max": max(intervals) if intervals else None,
                                        "dropped_estimate": sum(value > threshold for value in intervals) if threshold else None},
            "response_count": self.response_count,
            "events": self.events,
        }
        path = DATA_DIR / f"poc-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


def parse_args(argv: list[str] | None = None) -> PocConfig:
    parser = argparse.ArgumentParser(description="TCIPA PsychoPy maximum-matrix PoC")
    parser.add_argument("--rows", type=int, default=10)
    parser.add_argument("--columns", type=int, default=25)
    parser.add_argument("--symbol-type", choices=SYMBOL_TYPES, default="cauc")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args(argv)
    return PocConfig(args.rows, args.columns, args.symbol_type, args.seed)


def main(argv: list[str] | None = None) -> int:
    config = parse_args(argv)
    config.validate()
    report = MatrixPoc(config, check_environment()).run()
    print(f"PoC report: {report}")
    return 0
