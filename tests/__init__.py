"""Makes `python3 -m unittest tests.<module>` work: the modules import the sibling `support`
as a top-level module, which `discover -s tests` puts on sys.path but a dotted name does not."""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
if _here not in sys.path:
    sys.path.insert(0, _here)
