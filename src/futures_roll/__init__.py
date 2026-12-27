"""Stitch single futures contracts into one continuous price series.

Part of futures-roll by Viprasol Tech Private Limited (https://viprasol.com).
"""

from .bars import Bar, load_bars
from .core import Continuous, Roll, Row, build

__version__ = "0.1.0"
__all__ = ["Bar", "Continuous", "Roll", "Row", "build", "load_bars"]
