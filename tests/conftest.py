# tests/conftest.py
# Pytest configuration for the autoscaler test suite.
# Sets up sys.path so tests can import from all service directories.

import sys
from pathlib import Path

# Project root
ROOT = Path(__file__).parent.parent

# Add all service directories to path
sys.path.insert(0, str(ROOT / "forecasting-service"))
sys.path.insert(0, str(ROOT / "carbon-cost-service"))
sys.path.insert(0, str(ROOT / "controller"))
