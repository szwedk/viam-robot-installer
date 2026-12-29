#!/usr/bin/env python3
"""Run the Unitree installer for the A2-W development computer."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from products.unitree.install import cli

if __name__ == "__main__":
    cli("a2w")
