import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))  # the code lives in backend/

from stuck_candidates.cli import main  # noqa: E402

sys.exit(main())
