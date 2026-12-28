"""Odinson Switchwright: provider-independent model routing and collaborating specialist agents."""
__version__ = "0.2.1"

from .models import ModelSpec, TaskProfile  # noqa: E402,F401
from .router import Policy, Router  # noqa: E402,F401
from .config import build_system, load_config  # noqa: E402,F401
