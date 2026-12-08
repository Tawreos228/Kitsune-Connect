"""Compatibility import for the Windows proxy adapter."""

import sys

from kitsune.shared import windows_proxy

sys.modules[__name__] = windows_proxy
