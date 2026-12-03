"""Render real front buffers after another native window steals the GL context.

Uses a synthetic participant and an isolated output directory; no physical
input or display timing calibration is performed.
"""
from pathlib import Path
import argparse
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for synthetic data and rendered images")
    parser.add_argument("--mode", choices=("KEYBOARD", "BUTTON"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    if args.mode is None:
        # Keep intentionally invalid GL-context controls isolated: destroying
        # the peer context can invalidate pyglet's shared font texture cache.
        report = []
        for mode in ("KEYBOARD", "BUTTON"):
            destination = args.output / mode.lower()
            subprocess.run([sys.executable, str(Path(__file__).resolve()), str(destination), "--mode", mode], check=True)
            report.extend(json.loads((destination / "render-validation.json").read_text(encoding="utf-8")))
        (args.output / "render-validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return

    import pyglet
    from PIL import ImageStat
    from tcipa_psychopy import experiment
    from tcipa_psychopy.config import SessionConfig
    from tcipa_psychopy.hurst_monitor_view import restore_window_context
    from tcipa_psychopy.keyboard_input import InputKey
    from tcipa_psychopy.models import Participant
    from tcipa_psychopy.network import NetworkConfig
    from tcipa_psychopy.preflight import check_environment

    experiment.DATA_DIR = args.output
    report = []
    for mode in (args.mode,):
        app = experiment.PsychoPyExperiment(
            SessionConfig(input_mode=mode, button_layout="TRIANGLE", monitor_enabled=False),
            Participant("SYNTHETIC-CONTEXT", name="Synthetic context validation"),
            check_environment(), NetworkConfig(),
        )
        peer = None
        try:
            app.hurst_monitor = None
            peer = pyglet.window.Window(width=100, height=100, visible=False)
            app.engine.prepare()
            app.keyboard.get_keys = lambda keys: [InputKey("return", 0)]

            def capture(stage):
                frame = app.window._getFrame(buffer="front")
                deviation = max(ImageStat.Stat(frame).stddev)
                frame.save(args.output / f"{mode.lower()}-{stage}.png")
                report.append({"mode": mode, "stage": stage, "pixel_stddev": deviation})
                print(report[-1], flush=True)
                return deviation

            # Reproduce the former drawing path with a stale context cache.
            restore_window_context(app.window)
            app.window.flip()
            peer.switch_to()
            app.rule_image.draw()
            app.rule_explanation.draw()
            app.instructions.draw()
            app._draw_exit_button()
            app.window.flip()
            assert capture("unrestored-control") < 1, "Control did not reproduce an empty frame"

            peer.switch_to()
            assert app._wait_for_start()
            assert capture("instructions") > 5, "Instructions are blank"

            app._set_page(app.engine.begin())
            peer.switch_to()
            app._flip_for_response()
            assert capture("experiment") > 5, "Experiment is blank"

            # Exercise rendering the next response and the end screen too.
            peer.switch_to()
            app._record_decision("I", .2)
            assert capture("next-response") > 5, "Next stimulus is blank"
            app.engine.abort()
            result = app._finish_report()
            peer.switch_to()
            app._show_end_page(None, result[3])
            assert capture("end") > 5, "End screen is blank"
        finally:
            if peer is not None:
                peer.close()
            app.window.close()
    (args.output / "render-validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
