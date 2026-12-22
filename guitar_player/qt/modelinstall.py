"""Installing the analysis model from the settings window: the published download or a
file the user downloaded, streamed and checked off the UI thread (music_model.install_encoder)."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal

from .. import music_model
from ..i18n import tr


class Installer(QObject):
    progress = Signal(int, int)        # bytes done, bytes in all
    installed = Signal()
    cancelled = Signal()
    failed = Signal(str)               # why

    def __init__(self):
        super().__init__()
        self.stop = threading.Event()
        self.thread = None

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, source):
        """source: music_model.ENCODER_URL or a file path."""
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, args=(source,), daemon=True, name='model-install')
        self.thread.start()

    def _run(self, source):
        try:
            music_model.install_encoder(source, self.progress.emit, self.stop.is_set)
        except music_model.InstallCancelled:
            self.cancelled.emit()
        except ValueError as exc:          # not the published file
            self.failed.emit(str(exc))
        except OSError as exc:             # the download or the copy failed
            self.failed.emit(tr('error.model.failed', reason=exc))
        else:
            self.installed.emit()
