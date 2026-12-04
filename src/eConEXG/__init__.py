__all__ = [
    "triggerBoxWired",
    "triggerBoxWireless",
    "lightStimulator",
    "iRecorder",
    "iFocus",
    "DFocus",
    "eConAlpha",
    "iSensysS",
    "iSensysC",
]
from .version import __version__  # noqa: F401
from .triggerBox import triggerBoxWired, triggerBoxWireless, lightStimulator
from .iRecorder import iRecorder
from .iFocus import iFocus
from .DFocus import DFocus
from .eConAlpha import eConAlpha
from .iSensysS import iSense as iSensysS

try:
    from .iSensysC import iSense as iSensysC
except (ImportError, RuntimeError):
    iSensysC = None  # type: ignore[assignment]
