import sys
from pathlib import Path

# The worker's modules sit next to this folder (the image copies them flat into /srv).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
