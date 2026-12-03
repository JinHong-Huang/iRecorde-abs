from __future__ import annotations

import warnings
import sys
import traceback
from dataclasses import asdict, replace
from datetime import datetime
from math import ceil
from pathlib import Path
from time import perf_counter

from .config import SessionConfig
from .engine import ExperimentEngine
from .fonts import select_ui_font
from .hurst_monitor_view import HurstMonitorWindow, logical_window_size, restore_window_context
from .keyboard_input import create_keyboard_input
from .layout import calculate_matrix_layout, response_button_positions
from .models import Page, Participant, SessionState
from .network import BackgroundEnvironmentTask, NetworkConfig, upload_files
from .paths import DATA_DIR, RULE_IMAGE, SYMBOL_TYPES, figure_path
from .preflight import PreflightResult, check_environment
from .storage import LocalSessionWriter
from .local_relay import DEFAULT_RELAY, StudentPublisher


KEY_TO_DECISION = {"j": "I", "k": "Y", "l": "N"}


class PsychoPyExperiment:
    """PsychoPy adapter around the display-independent second-week engine."""

    def __init__(
        self,
        config: SessionConfig,
        participant: Participant,
        preflight: PreflightResult,
        network_config: NetworkConfig | None = None,
        mode="standalone", relay_dir=DEFAULT_RELAY, transport=None,
    ):
        from psychopy import core, event, visual

        config = mode_config(config, mode)
        self.mode = mode
        relay_dir = Path(relay_dir)
        config.validate()
        self.config, self.participant, self.preflight = config, participant, preflight
        self.network_config = network_config or NetworkConfig.from_environment()
        self.core, self.visual = core, visual
        self.startup_log = DATA_DIR / "startup-latest.log"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.startup_log.write_text("TCIPA startup\n", encoding="utf-8")
        self._loading_text = None
        self._startup_stage("Creating experiment window")
        try:
            # Windows drivers can stall in the automatic blank-screen timing
            # probe. Keep normal flip/vsync behavior, but skip startup probes.
            self.window = visual.Window(size=(1600, 1000), fullscr=False, units="pix", color="white",
                                        checkTiming=sys.platform != "win32")
            restore_window_context(self.window)
            self._loading_text = visual.TextStim(
                self.window, text="", font="Arial", height=26, color="black", units="pix", autoLog=False,
            )
            self._initialize_session(event, relay_dir, transport)
        except BaseException:
            self._startup_stage("Startup failed\n" + traceback.format_exc(), draw=False)
            try:
                if getattr(self, "publisher", None) is not None:
                    self.publisher.close()
            finally:
                if getattr(self, "window", None) is not None:
                    self.window.close()
            raise

    def _startup_stage(self, message: str, draw: bool = True) -> None:
        with self.startup_log.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().astimezone().isoformat(timespec='milliseconds')} {message}\n")
        if draw and self._loading_text is not None:
            restore_window_context(self.window)
            self._loading_text.text = "Loading TCIPA...\n\n" + message
            self._loading_text.draw()
            self.window.flip()

    def _initialize_session(self, event, relay_dir, transport) -> None:
        from PIL import Image

        config, participant, preflight = self.config, self.participant, self.preflight
        mode = self.mode
        self._startup_stage("Initializing input")
        self.keyboard = create_keyboard_input()
        self.mouse = event.Mouse(win=self.window)
        self.response_clock = self.core.Clock()
        self._mouse_was_down = False
        self._mouse_clicked_position = None
        self._startup_stage("Loading interface font")
        self.ui_font = select_ui_font()
        if not self.ui_font.supports_chinese:
            warnings.warn(
                "No Chinese-capable UI font was found; TCIPA is using English interface text. "
                "Install a Chinese-capable system font to enable Chinese.",
                RuntimeWarning,
                stacklevel=2,
            )
        self._startup_stage("Preparing local session files")
        self.writer = LocalSessionWriter(
            DATA_DIR,
            participant,
            {
                "config": asdict(config),
                "mode": mode,
                "local_relay": str(relay_dir.resolve()) if mode == "student" else None,
                "relay_transport": transport.identity if mode == "student" and transport is not None else "directory",
                "random_seed": config.seed,
                "python_version": preflight.python_version,
                "psychopy_version": preflight.psychopy_version,
                "ui_font_family": self.ui_font.family or "PsychoPy default",
                "ui_font_file": str(self.ui_font.file) if self.ui_font.file else None,
                "ui_language": "zh-CN" if self.ui_font.supports_chinese else "en",
                "keyboard_backend": self.keyboard.backend_name,
                "response_timing": "mouse_poll_since_flip" if config.input_mode == "BUTTON" else "keyboard_event_since_flip",
                "startup_refresh_probe": "skipped_windows" if sys.platform == "win32" else "enabled",
                "network": self.network_config.public_metadata(),
                "session_created_wall_time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            },
        )
        self.publisher = StudentPublisher(DATA_DIR, relay_dir, transport).start() if mode == "student" else None
        self.environment_task = BackgroundEnvironmentTask(self.network_config)
        self.environment_task.start()
        self.engine = ExperimentEngine(config, participant, self.writer, self.core.getTime)
        self._startup_stage("Loading symbol images")
        self.images = {
            (kind, number): Image.open(figure_path(kind, number)).convert("RGBA").copy()
            for kind in SYMBOL_TYPES for number in range(10)
        }
        self._startup_stage("Preparing experiment display")
        self._create_stimuli()
        self.actual_refresh_hz = None
        if sys.platform != "win32":
            self._startup_stage("Measuring display refresh rate")
            self.actual_refresh_hz = self.window.getActualFrameRate(nIdentical=20, nMaxFrames=200)
        self.window.recordFrameIntervals = False
        self.discarded_response_events = 0
        self._startup_stage("Ready for instructions")

    def _create_stimuli(self) -> None:
        win_w, win_h = logical_window_size(self.window)
        panel_width = 310
        triangle_buttons = self.config.input_mode == "BUTTON" and self.config.button_layout == "TRIANGLE"
        footer_height = 420 if triangle_buttons else 140
        self.layout = calculate_matrix_layout((win_w - panel_width, win_h - footer_height), self.config.rows, self.config.columns)
        self.matrix_x_offset = panel_width / 2
        self.rule_column_x = [-win_w / 2 + 70 + column * 80 for column in range(3)]
        self.cells = [
            self.visual.ImageStim(
                self.window, image=self.images[(self.config.symbol_type, 0)],
                pos=(self.layout.position(row, column)[0] + self.matrix_x_offset, self.layout.position(row, column)[1]),
                size=(self.layout.cell_size * .76, self.layout.cell_size * .76), units="pix", interpolate=True,
            )
            for row in range(self.config.rows) for column in range(self.config.columns)
        ]
        self.row_highlight = self.visual.Rect(self.window, width=self.layout.cell_size * self.config.columns,
            height=self.layout.cell_size, lineColor="#4da3ff", lineWidth=2, fillColor=None, units="pix")
        self.cell_highlight = self.visual.Rect(self.window, width=self.layout.cell_size, height=self.layout.cell_size,
            lineColor="#ff3b30", lineWidth=max(2, int(self.layout.cell_size / 16)), fillColor=None, units="pix")
        self.rule_cells = [self.visual.ImageStim(self.window, image=self.images[(self.config.symbol_type, 0)],
            size=(min(54, self.layout.cell_size * .76),) * 2, units="pix") for _ in range(self.config.rows * 3)]
        self.symbol_grid = []
        for left, top, rows, columns, width, height in (
            (self.layout.left + self.matrix_x_offset, self.layout.top,
             self.config.rows, self.config.columns, self.layout.cell_size, self.layout.cell_size),
            (self.rule_column_x[0] - 40, self.layout.top,
             1 if self.config.difficulty == "EASY" else self.config.rows, 3, 80, self.layout.cell_size),
        ):
            for column in range(columns + 1):
                x = left + column * width
                self.symbol_grid.append(self.visual.Line(
                    self.window, start=(x, top), end=(x, top - rows * height),
                    lineColor="#d6d6d6", lineWidth=1, units="pix",
                ))
            for row in range(rows + 1):
                y = top - row * height
                self.symbol_grid.append(self.visual.Line(
                    self.window, start=(left, y), end=(left + columns * width, y),
                    lineColor="#d6d6d6", lineWidth=1, units="pix",
                ))
        text_font = {"font": self.ui_font.family}
        if self.ui_font.file is not None and not self.ui_font.system_installed:
            text_font["fontFiles"] = [str(self.ui_font.file)]
        self.text_font = text_font
        column_label_y = self.layout.top + 24
        self.matrix_column_labels = [
            self.visual.TextStim(
                self.window, text=str(column + 1),
                pos=(self.layout.position(0, column)[0] + self.matrix_x_offset, column_label_y),
                height=18, color="#444444", units="pix", **text_font,
            ) for column in range(self.config.columns)
        ]
        self.matrix_row_labels = [
            self.visual.TextStim(
                self.window, text=str(row + 1),
                pos=(self.layout.left + self.matrix_x_offset - 22, self.layout.position(row, 0)[1]),
                height=18, color="#444444", units="pix", **text_font,
            ) for row in range(self.config.rows)
        ]
        rule_column_text = ("阳性", "阳性", "特殊") if self.ui_font.supports_chinese else ("Target", "Target", "Special")
        self.rule_column_labels = [
            self.visual.TextStim(
                self.window, text=label, pos=(x, column_label_y),
                height=18, color="#444444", units="pix", **text_font,
            ) for x, label in zip(self.rule_column_x, rule_column_text)
        ]
        self.rule_row_labels = [
            self.visual.TextStim(
                self.window,
                text=("全部" if self.ui_font.supports_chinese else "All") if self.config.difficulty == "EASY" else str(row + 1),
                pos=(-win_w / 2 + 15, self.layout.position(row, 0)[1]),
                height=14, color="#444444", units="pix", **text_font,
            ) for row in range(1 if self.config.difficulty == "EASY" else self.config.rows)
        ]
        self.region_labels = [
            self.visual.TextStim(
                self.window, text=text, pos=pos, height=height, color="#333333",
                units="pix", **text_font,
            ) for text, pos, height in (
                ("特殊符号区" if self.ui_font.supports_chinese else "Reference symbols",
                 (self.rule_column_x[1], self.layout.top + 85), 22),
                ("实验判断区（普通符号）" if self.ui_font.supports_chinese else "Symbols to judge",
                 (self.matrix_x_offset, self.layout.top + 85), 22),
            )
        ]
        divider_x = -win_w / 2 + panel_width - 20
        self.region_divider = self.visual.Line(
            self.window, start=(divider_x, self.layout.top + 105),
            end=(divider_x, -self.layout.top - 24), lineColor="#999999", lineWidth=2, units="pix",
        )
        timer_width = 172
        timer_x = self.rule_column_x[0] - 40 + timer_width / 2
        timer_y = -win_h / 2 + 48
        self.timer_panel = self.visual.Rect(
            self.window, pos=(timer_x, timer_y), width=timer_width, height=64,
            fillColor="#eff4f9", lineColor="#c5d3e1", lineWidth=1, units="pix",
        )
        self.timer_label = self.visual.TextStim(
            self.window, text="剩余时间" if self.ui_font.supports_chinese else "Time remaining",
            pos=(timer_x, timer_y + 16), height=15, color="#455a70", units="pix", **text_font,
        )
        self.timer_value = self.visual.TextStim(
            self.window, text="", pos=(timer_x, timer_y - 9), height=28, bold=True,
            color="#142e49", units="pix", **text_font,
        )
        self.status = self.visual.TextStim(
            self.window, pos=(0, -win_h / 2 + (270 if triangle_buttons else 100)), height=19,
            color="black", units="pix", **text_font,
        )
        instructions = (
            "TCIPA 实验\n\nJ = Ignore，K = Yes，L = No。\n按 Space 或 Enter 开始；按 Escape 安全中止。"
            if self.ui_font.supports_chinese else
            "TCIPA Experiment\n\nJ = Ignore, K = Yes, L = No.\nPress Space or Enter to start; press Escape to abort safely."
        )
        if self.config.input_mode == "BUTTON":
            instructions = (
                "TCIPA 实验（按钮模式）\n\n点击底部 Ignore / Yes / No 按钮作答。\n按 Space 或 Enter 开始；按 Escape 安全中止。"
                if self.ui_font.supports_chinese else
                "TCIPA Experiment (buttons)\n\nClick Ignore / Yes / No to respond.\nPress Space or Enter to start; Escape to abort."
            )
        self.instructions = self.visual.TextStim(
            self.window, text=instructions, pos=(0, -365), color="black", height=25,
            wrapWidth=1050, units="pix", **text_font,
        )
        if self.mode == "student":
            self.instructions.text += "\n学生端 / Student · 本地监控关闭 / Monitor disabled"
        self.submission_status = self.visual.TextStim(
            self.window, pos=(0, win_h / 2 - 20), height=15,
            color="#333333", units="pix", **text_font,
        )
        self.rule_image = self.visual.ImageStim(
            self.window, image=str(RULE_IMAGE), pos=(-330, 45), size=(420, 604),
            units="pix", interpolate=True,
        )
        rule_explanation = (
            "实验规则\n\n"
            "1. 首先判断当前字符是否为阳性符号。\n\n"
            "2. 如果不是阳性符号，选择 Ignore（忽略），按 J。\n\n"
            "3. 如果是阳性符号，再判断同一行的前一个字符是否为特殊符号。\n\n"
            "4. 前一个字符是特殊符号：选择 Yes，按 K。\n\n"
            "5. 前一个字符不是特殊符号：选择 No，按 L。\n\n"
            "注意：行首没有前一个字符；当前字符为阳性时，选择 No。"
            if self.ui_font.supports_chinese else
            "Experiment rules\n\n"
            "1. Check whether the current symbol is a target.\n\n"
            "2. If it is not a target, choose Ignore: press J.\n\n"
            "3. If it is a target, check the previous symbol in the same row.\n\n"
            "4. If the previous symbol is special, choose Yes: press K.\n\n"
            "5. Otherwise, choose No: press L.\n\n"
            "Note: A target at the start of a row always requires No."
        )
        if self.config.input_mode == "BUTTON":
            for key, label in (("J", "Ignore"), ("K", "Yes"), ("L", "No")):
                rule_explanation = rule_explanation.replace(f"按 {key}", f"点击 {label} 按钮")
                rule_explanation = rule_explanation.replace(f"press {key}", f"click {label}")
        self.rule_explanation = self.visual.TextStim(
            self.window, text=rule_explanation, pos=(10, 315), color="black", height=25,
            wrapWidth=600, alignText="left", anchorHoriz="left", anchorVert="top",
            units="pix", **text_font,
        )
        self.end_message = self.visual.TextStim(
            self.window, color="black", height=31, wrapWidth=1050, units="pix", **text_font,
        )
        exit_position = (win_w / 2 - 70, -win_h / 2 + 38)
        self.exit_button = self.visual.Rect(
            self.window, pos=exit_position, width=105, height=46, units="pix",
            fillColor="#d9534f", lineColor="#b52b27", lineWidth=2,
        )
        self.exit_button_text = self.visual.TextStim(
            self.window,
            text="退出" if self.ui_font.supports_chinese else "Exit",
            pos=exit_position,
            height=20,
            color="white",
            units="pix",
            **text_font,
        )
        self.response_buttons = []
        self._button_feedback = None
        self._response_button_size = (80, 80) if triangle_buttons else (170, 54)
        self._response_label_height = 20 if triangle_buttons else 24
        positions = response_button_positions((win_w, win_h), self.config.button_layout)
        for position, (decision, label, fill, text_color) in zip(positions, (
            ("I", "Ignore", "#f2c94c", "black"),
            ("Y", "Yes", "#d9363e", "white"),
            ("N", "No", "#2468c9", "white"),
        )):
            if triangle_buttons:
                button = self.visual.Circle(
                    self.window, pos=position, radius=.5, size=self._response_button_size, edges=96, units="pix",
                    fillColor=fill, lineColor=fill,
                )
            else:
                button = self.visual.Rect(
                    self.window, pos=position, width=170, height=54, units="pix",
                    fillColor=fill, lineColor=fill,
                )
            label_stimulus = self.visual.TextStim(
                self.window, text=label, pos=position, height=self._response_label_height, color=text_color,
                units="pix", **text_font,
            )
            self.response_buttons.append((decision, button, label_stimulus))

    def _draw_exit_button(self) -> None:
        if getattr(self, "publisher", None) is not None:
            self.submission_status.text = '学生端 / Student · ' + self.publisher.status.get(
                self.writer._metadata['session_id'], '等待发送 / Pending submission')
            self.submission_status.draw()
        self.exit_button.draw()
        self.exit_button_text.draw()

    def _exit_clicked(self) -> bool:
        mouse_down = bool(self.mouse.getPressed()[0])
        clicked = mouse_down and not self._mouse_was_down and self.exit_button.contains(self.mouse.getPos())
        self._mouse_clicked_position = self.mouse.getPos() if mouse_down and not self._mouse_was_down else None
        self._mouse_was_down = mouse_down
        return clicked

    def _handle_button_click(self) -> bool:
        if self._mouse_clicked_position is None:
            return False
        position = self._mouse_clicked_position
        self._mouse_clicked_position = None
        for decision, button, _ in self.response_buttons:
            if button.contains(position):
                rt = self.response_clock.getTime()
                self._button_feedback = (decision, perf_counter())
                self._record_decision(decision, rt)
                return True
        return False

    def _draw_response_buttons(self) -> None:
        feedback = self._button_feedback
        elapsed = perf_counter() - feedback[1] if feedback else 0
        if feedback and elapsed >= .16:
            self._button_feedback = feedback = None
        for decision, button, label in self.response_buttons:
            active = feedback is not None and decision == feedback[0]
            strength = (1 - elapsed / .16) if active else 0
            scale = 1 - .08 * strength
            button.size = tuple(dimension * scale for dimension in self._response_button_size)
            button.lineColor = "#333333" if active else button.fillColor
            button.lineWidth = 3 if active else 1
            label.height = self._response_label_height * scale
            button.draw()
            label.draw()

    def _set_page(self, page: Page) -> None:
        for stimulus, symbol in zip(self.cells, page.symbols):
            stimulus.image = self.images[(self.config.symbol_type, symbol)]
        for row, rule in enumerate(page.rules):
            if self.config.difficulty == "EASY":
                y = self.layout.position(0, 0)[1]
            else:
                y = self.layout.position(row, 0)[1]
            for offset, symbol in enumerate((*rule.targets, rule.special)):
                rule_cell = self.rule_cells[row * 3 + offset]
                rule_cell.image = self.images[(self.config.symbol_type, symbol)]
                rule_cell.pos = (self.rule_column_x[offset], y)
        if self.config.difficulty == "EASY":
            for rule_cell in self.rule_cells[3:]:
                rule_cell.opacity = 0
            for rule_cell in self.rule_cells[:3]:
                rule_cell.opacity = 1
        else:
            for rule_cell in self.rule_cells:
                rule_cell.opacity = 1

    def _draw_page(self) -> None:
        assert self.engine.page is not None
        # Native/Qt window events can change the real GL context even when
        # the optional monitor is disabled. Rebind before drawing, not only
        # before flip (which would swap a still-empty experiment buffer).
        restore_window_context(self.window)
        for line in self.symbol_grid:
            line.draw()
        self.region_divider.draw()
        for label in (*self.region_labels, *self.matrix_column_labels, *self.matrix_row_labels,
                      *self.rule_column_labels, *self.rule_row_labels):
            label.draw()
        for stimulus in self.cells:
            stimulus.draw()
        row, column = divmod(self.engine.index, self.config.columns)
        self.row_highlight.pos = (self.matrix_x_offset, self.layout.position(row, 0)[1])
        self.row_highlight.draw()
        self.cell_highlight.pos = (self.layout.position(row, column)[0] + self.matrix_x_offset, self.layout.position(row, column)[1])
        self.cell_highlight.draw()
        visible_rules = 3 if self.config.difficulty == "EASY" else self.config.rows * 3
        for rule_cell in self.rule_cells[:visible_rules]:
            rule_cell.draw()
        deadline = self.engine.deadline
        remaining = max(0, ceil(deadline - self.core.getTime())) if deadline is not None else 0
        minutes, seconds = divmod(remaining, 60)
        timer_text = f"{minutes:02d}:{seconds:02d}"
        if self.timer_value.text != timer_text:
            self.timer_value.text = timer_text
        self.timer_panel.draw()
        self.timer_label.draw()
        self.timer_value.draw()
        if self.ui_font.supports_chinese:
            self.status.text = f"第 {self.engine.page.number} 页  {self.engine.index + 1}/{len(self.cells)}  J=Ignore K=Yes L=No Esc=中止"
        else:
            self.status.text = f"Page {self.engine.page.number}  {self.engine.index + 1}/{len(self.cells)}  J=Ignore K=Yes L=No Esc=Abort"
        if self.config.input_mode == "BUTTON":
            self.status.text = self.status.text.replace(
                "J=Ignore K=Yes L=No", "点击按钮作答" if self.ui_font.supports_chinese else "Click a response button",
            )
            self._draw_response_buttons()
        self.status.draw()
        self._draw_exit_button()

    def _flip_for_response(self) -> None:
        self._draw_page()
        self.keyboard.reset_on_flip(self.window)
        if self.config.input_mode == "BUTTON":
            self.window.callOnFlip(self.response_clock.reset)
        if self.config.monitor_enabled:
            restore_window_context(self.window)
        self.window.flip()
        self.engine.presented()

    def _wait_for_start(self) -> bool:
        self.keyboard.clear_events()
        first_frame = True
        while True:
            restore_window_context(self.window)
            self.rule_image.draw()
            self.rule_explanation.draw()
            self.instructions.draw()
            self._draw_exit_button()
            self.window.flip()
            if first_frame:
                self._startup_stage("Instructions displayed", draw=False)
                first_frame = False
            if self._exit_clicked():
                self.engine.abort()
                return False
            for key in self.keyboard.get_keys(["space", "return", "escape"]):
                if key.name == "escape":
                    self.engine.abort()
                    return False
                return True
            self.core.wait(.005, hogCPUperiod=.002)

    def _handle_response_keys(self, keys) -> None:
        # One batch was collected for one visible target. Later events in that
        # batch cannot be responses to targets that have not been displayed yet.
        if any(key.name == "escape" for key in keys):
            self.engine.abort()
            return
        self.discarded_response_events += max(0, len(keys) - 1)
        key = keys[0]
        self._record_decision(KEY_TO_DECISION[key.name], float(key.rt or 0.0))

    def _record_decision(self, decision: str, rt: float) -> None:
        record = self.engine.record_response(decision, rt)
        if record is not None and self.hurst_monitor is not None:
            self.hurst_monitor.update()
        if not self.engine.is_finished:
            assert self.engine.page is not None
            self._set_page(self.engine.page)
            self._flip_for_response()

    def _open_hurst_monitor(self) -> None:
        self.hurst_monitor = HurstMonitorWindow(
            self.visual, self.engine.hurst_state, self.text_font, self.ui_font.supports_chinese,
        )
        # The newly opened monitor must not take keyboard focus from the task.
        self.window.winHandle.activate()

    def run(self):
        fatal_error: BaseException | None = None
        self.hurst_monitor = None
        try:
            self.engine.prepare()
            started = self._wait_for_start()
            if started:
                if self.config.monitor_enabled:
                    self._open_hurst_monitor()
                self._set_page(self.engine.begin())
                self._flip_for_response()
                self.window.frameIntervals = []
                self.window.nDroppedFrames = 0
                self.window.recordFrameIntervals = True
            while started and not self.engine.tick():
                if self.hurst_monitor is not None:
                    self.hurst_monitor.poll_events()
                if self._exit_clicked():
                    self.engine.abort()
                    break
                keys = self.keyboard.get_keys(
                    [*KEY_TO_DECISION, "escape"] if self.config.input_mode == "KEYBOARD" else ["escape"],
                )
                if keys:
                    self._handle_response_keys(keys)
                    continue
                if self.config.input_mode == "BUTTON" and self._handle_button_click():
                    continue
                if not keys:
                    # Keep refreshing without resetting the stimulus RT clock.
                    self._draw_page()
                    self.window.flip()
                    continue
        except BaseException as exc:
            fatal_error = exc
            self.engine.fail()
            self.writer.update_metadata(fatal_error={"type": type(exc).__name__, "message": str(exc)})
        finally:
            self.window.recordFrameIntervals = False
            try:
                if self.hurst_monitor is not None:
                    self.hurst_monitor.close()
                result = self._finish_report()
                self._show_end_page(fatal_error, result[3])
            finally:
                self.window.close()
                if getattr(self, "publisher", None) is not None:
                    self.publisher.close()
        if fatal_error is not None:
            raise fatal_error
        return result[:3]

    def _finish_report(self):
        if not self.engine.is_finished:
            self.engine.abort()
        intervals = list(self.window.frameIntervals)
        environment_result = self.environment_task.collect()
        self.writer.update_metadata(
            actual_refresh_hz=self.actual_refresh_hz,
            discarded_response_events=self.discarded_response_events,
            frame_interval_seconds={
                "interpretation": "Continuous experiment flips; excludes instructions and end screen; includes page transitions and writes",
                "count": len(intervals),
                "mean": sum(intervals) / len(intervals) if intervals else None,
                "max": max(intervals) if intervals else None,
                "raw": intervals,
                "dropped_frames": self.window.nDroppedFrames,
                "diagnostic_threshold_seconds": self.window.refreshThreshold,
                "acceptance_threshold": None,
            },
            environment=environment_result.as_dict(),
        )
        upload_result = upload_files(
            self.network_config,
            [self.writer.trials_path, self.writer.compatibility_path, self.writer.metadata_path],
        )
        self.writer.update_metadata(upload=upload_result.as_dict())
        return (
            self.writer.trials_path,
            self.writer.compatibility_path,
            self.writer.metadata_path,
            upload_result,
        )

    def _show_end_page(self, fatal_error: BaseException | None, upload_result) -> None:
        if fatal_error is not None:
            heading = "实验发生致命错误" if self.ui_font.supports_chinese else "Fatal experiment error"
            detail = f"{type(fatal_error).__name__}: {fatal_error}"
        elif self.engine.state is SessionState.ABORTED:
            heading = "实验已由用户中止，已完成数据已保存" if self.ui_font.supports_chinese else "Experiment aborted; completed trials were saved"
            detail = ""
        elif upload_result.status == "failed":
            heading = "实验已完成，本地数据安全；上传失败" if self.ui_font.supports_chinese else "Experiment completed and saved locally; upload failed"
            detail = upload_result.message or ""
        else:
            heading = "实验完成，数据已安全保存" if self.ui_font.supports_chinese else "Experiment completed; data saved safely"
            detail = ""
        prompt = "\n\n按 Space、Enter、Escape 或点击退出，返回开始界面" if self.ui_font.supports_chinese else "\n\nPress Space, Enter, Escape or click Exit to return to setup"
        self.end_message.text = f"{heading}\n{detail}{prompt}"
        self.keyboard.clear_events()
        while True:
            restore_window_context(self.window)
            self.end_message.draw()
            self._draw_exit_button()
            self.window.flip()
            if self._exit_clicked():
                return
            if self.keyboard.get_keys(["space", "return", "escape"]):
                return
            self.core.wait(.01, hogCPUperiod=.002)


def run_session(
    config: SessionConfig,
    participant: Participant,
    network_config: NetworkConfig | None = None,
    mode="standalone", relay_dir=DEFAULT_RELAY, transport=None,
):
    return PsychoPyExperiment(config, participant, check_environment(), network_config, mode, relay_dir, transport).run()


def mode_config(config, mode):
    """Enforce the student invariant even when called outside the CLI."""
    return replace(config, monitor_enabled=False) if mode == "student" else config
