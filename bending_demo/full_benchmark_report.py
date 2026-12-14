"""Catalogue report, refreshed after each completed run."""
import importlib
from pathlib import Path
import full_benchmark_view
_view_mtime=0
def generate(record,out,web_target):
    global _view_mtime
    mtime=(Path(__file__).parent/'full_benchmark_view.py').stat().st_mtime_ns
    if mtime!=_view_mtime:
        importlib.reload(full_benchmark_view);_view_mtime=mtime
    full_benchmark_view.generate(record,out,web_target)
