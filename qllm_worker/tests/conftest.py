import sys
from pathlib import Path

# The worker's modules sit next to this folder (the image copies them flat into /srv).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_configure(config):
    config.addinivalue_line("markers", "model: needs the real pinned Qwen files in models/cache (slow, skipped when absent)")
