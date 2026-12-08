"""Launch Kitsune and expose the desktop classes at their original import path."""

import sys

from kitsune.desktop.application import main
from kitsune.desktop.backend import Backend
from kitsune.desktop.shell import AppController, HotkeyManager, SingleInstanceServer
from kitsune.modules import tunnel as engine


if __name__ == "__main__":
    sys.exit(main())
