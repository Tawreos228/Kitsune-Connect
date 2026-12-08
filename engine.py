"""Compatibility import for the VPN engine."""

import sys

from kitsune.modules import tunnel

# Use the same module object for legacy callers and the desktop backend.
sys.modules[__name__] = tunnel
