"""Native PsychoPy monitor; stimulus geometry changes only after a response."""

from __future__ import annotations

import sys

import numpy as np

from .hurst_monitor import HurstState


def logical_window_size(window) -> tuple[int, int]:
    """Return logical pixel dimensions (matches units='pix' on macOS Retina)."""
    client = getattr(window, "clientSize", None)
    if client is not None and len(client) >= 2 and client[0] > 0 and client[1] > 0:
        return int(client[0]), int(client[1])
    return int(window.size[0]), int(window.size[1])


def restore_window_context(window) -> None:
    if sys.platform.startswith("linux") or sys.platform == "win32":
        from psychopy.visual import globalVars

        # Xlib and Win32 resize events can switch the native context outside
        # PsychoPy's cache. Force a switch and restore the target viewport/FBO.
        globalVars.currWindow = None
        window._setCurrent()


class HurstMonitorView:
    def __init__(self, visual, window, state: HurstState, text_font, chinese: bool):
        self.state, self.chinese = state, chinese
        self.visual, self.window = visual, window
        win_w, win_h = logical_window_size(window)
        width = float(win_w)
        left = -width / 2
        top = min(350.0, float(win_h) / 2 - 90)
        self.bounds = (left + 62, left + width - 22, top - 400, top - 160)
        self.static = []

        def text(value, pos, height=17, **kwargs):
            return visual.TextStim(window, text=value, pos=pos, height=height,
                                   color="#333333", units="pix", **text_font, **kwargs)

        self.static.append(text("实时状态 · Hurst" if chinese else "Live Hurst monitor",
                                (left + width / 2, top + 30), 23))
        self.summary = text("", (left + 18, top - 8), 17, wrapWidth=width - 30,
                            anchorHoriz="left", anchorVert="top", alignText="left")
        x0, x1, y0, y1 = self.bounds
        self.static.append(text("log10(m)", ((x0 + x1) / 2, y0 - 38)))
        self.static.append(text("log10(R/S)", (left + 16, (y0 + y1) / 2), ori=90))
        self.static.append(text("R/S (blue)   Linear fit (red)",
                                ((x0 + x1) / 2, y1 + 20), 15))
        self.x_ticks, self.y_ticks = [], []
        for i in range(5):
            x, y = x0 + i / 4 * (x1 - x0), y0 + i / 4 * (y1 - y0)
            self.static.extend([
                visual.Line(window, start=(x, y0), end=(x, y1),
                            lineColor="#dddddd", units="pix"),
                visual.Line(window, start=(x0, y), end=(x1, y),
                            lineColor="#dddddd", units="pix"),
            ])
            self.x_ticks.append(text("", (x, y0 - 16), 13))
            self.y_ticks.append(text("", (x0 - 7, y), 13, anchorHoriz="right",
                                     alignText="right", wrapWidth=40))
        self.scatter_capacity = 128
        self._create_scatter()
        self.fit_line = visual.Line(window, start=(x0, y0), end=(x1, y1),
                                    lineColor="#c44e52", lineWidth=2, units="pix")
        self.fit_text = text("", (left + 18, y0 - 66), 17, wrapWidth=width - 30,
                             anchorHoriz="left", anchorVert="top", alignText="left")
        note = (
            "口径：刺激显示至作答 RT（秒）\n"
            "m：累计反应次数；R/S：修正重标极差\n"
            "MSE / MAE：双对数空间的残差指标。\n"
            "短序列仅供观察；零方差前缀不拟合。"
            if chinese else
            "Series: stimulus-to-response RT (seconds)\n"
            "m: response count; R/S: corrected range\n"
            "MSE / MAE: residuals in log-log space.\n"
            "Short runs are exploratory; zero SD skipped."
        )
        self.static.append(text(note, (left + 18, y0 - 170), 15, wrapWidth=width - 30,
                                anchorHoriz="left", anchorVert="top", alignText="left"))
        self.update()

    def _create_scatter(self) -> None:
        self.scatter = self.visual.ElementArrayStim(
            self.window, nElements=self.scatter_capacity, units="pix",
            xys=np.zeros((self.scatter_capacity, 2)), sizes=4,
            colors="#2458a6", opacities=np.zeros(self.scatter_capacity),
            elementTex=None, elementMask="circle", autoLog=False,
        )

    def update(self) -> None:
        state = self.state
        rs = f"{state.rs:.4f}" if state.rs is not None else "--"
        self.summary.text = (
            f"m = {state.count}   {'有效点' if self.chinese else 'points'} = {len(state.scales)}\n"
            f"{'均值' if self.chinese else 'Mean'} = {state.mean:.4f} s\n"
            f"SD = {state.std:.4f} s   R = {state.range:.4f} s\nR/S = {rs}"
        )
        xs, ys = np.asarray(state.log_scales), np.asarray(state.log_statistics)
        fit = state.fit
        xmin, xmax = (float(xs.min()), float(xs.max())) if len(xs) else (0.0, 1.0)
        fitted = [fit[0] * x + fit[1] for x in (xmin, xmax)] if fit else []
        values = [*ys, *fitted]
        ymin, ymax = (float(min(values)), float(max(values))) if values else (0.0, 1.0)
        xpad, ypad = max((xmax - xmin) * .06, .05), max((ymax - ymin) * .10, .05)
        xmin, xmax, ymin, ymax = xmin - xpad, xmax + xpad, ymin - ypad, ymax + ypad
        x0, x1, y0, y1 = self.bounds

        def points(x, y):
            return np.column_stack((x0 + (np.asarray(x) - xmin) / (xmax - xmin) * (x1 - x0),
                                    y0 + (np.asarray(y) - ymin) / (ymax - ymin) * (y1 - y0)))

        for i, (xtick, ytick) in enumerate(zip(self.x_ticks, self.y_ticks)):
            xtick.text = f"{xmin + i / 4 * (xmax - xmin):.2f}"
            ytick.text = f"{ymin + i / 4 * (ymax - ymin):.2f}"
        if len(xs):
            vertices = points(xs, ys)
            if len(xs) > self.scatter_capacity:
                while len(xs) > self.scatter_capacity:
                    self.scatter_capacity *= 2
                self._create_scatter()
            positions = np.zeros((self.scatter_capacity, 2))
            positions[:len(xs)] = vertices
            opacity = np.zeros(self.scatter_capacity)
            opacity[:len(xs)] = 1
            self.scatter.xys = positions
            self.scatter.opacities = opacity
        if fit is None:
            self.fit_text.text = ("等待至少 2 个有效前缀点\n（至少 4 次反应）进行拟合。" if self.chinese else
                                  "Waiting for 2 valid prefix points\n(at least 4 responses).")
        else:
            slope, intercept, r2, _ = fit
            endpoints = points([xs[0], xs[-1]], fitted)
            self.fit_line.start, self.fit_line.end = endpoints
            r2_text = f"{r2:.4f}" if r2 is not None else "--"
            self.fit_text.text = (f"{state.fit_method}: H = {slope:.4f}   R² = {r2_text}\n"
                                  f"y = {slope:.4f} x {intercept:+.4f}\n"
                                  f"MSE = {state.mse:.6f}\nMAE = {state.mae:.6f}")

    def draw(self) -> None:
        for stimulus in (*self.static, self.summary, *self.x_ticks, *self.y_ticks):
            stimulus.draw()
        if self.state.scales:
            self.scatter.draw()
        if self.state.fit is not None:
            self.fit_line.draw()
        self.fit_text.draw()


class HurstMonitorWindow:
    """A session-owned window refreshed only when response statistics change."""

    def __init__(self, visual, state: HurstState, text_font, chinese: bool):
        self.closed = False
        self.hidden = False
        self._needs_redraw = False
        self.window = visual.Window(
            size=(520, 850), fullscr=False, units="pix", color="white",
            allowGUI=True, waitBlanking=False, checkTiming=False, title="TCIPA · Hurst monitor",
        )
        try:
            self.window.winHandle.push_handlers(
                on_close=self._on_close, on_hide=self._on_hide, on_show=self._on_show,
                on_expose=self._on_expose,
            )
            self.view = HurstMonitorView(visual, self.window, state, text_font, chinese)
            self.update()
            self.hidden = True
            self.window.winHandle.minimize()
        except BaseException:
            self.close()
            raise

    def update(self) -> None:
        self._needs_redraw = True
        self._sync_visibility()
        if not self.closed and not self.hidden:
            restore_window_context(self.window)
            self.view.update()
            self.view.draw()
            self.window.flip()
            self._needs_redraw = False

    def poll_events(self) -> None:
        if not self.closed:
            self.window.winHandle.dispatch_events()
            self._sync_visibility()
            if self._needs_redraw and not self.hidden and not self.closed:
                self.update()

    def _sync_visibility(self) -> None:
        if sys.platform.startswith("linux") and not self.closed:
            # Read Xlib's actual mapping state; on_show can be absent or stale
            # when a window manager restores a minimized window.
            mapped = getattr(self.window.winHandle, "_mapped", None)
            if mapped is not None:
                hidden = not mapped
                if self.hidden and not hidden:
                    self._needs_redraw = True
                self.hidden = hidden

    def _on_hide(self):
        self.hidden = True

    def _on_show(self):
        self.hidden = False
        self._needs_redraw = True

    def _on_expose(self):
        self._needs_redraw = True

    def _on_close(self):
        self.close()
        return True  # Closing the monitor must not quit the experiment.

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.window.close()
