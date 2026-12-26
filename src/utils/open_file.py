import os
import subprocess
import sys
from pathlib import Path


def open_with_default_app(path: Path) -> None:
    """Open a file in the app this PC uses for its format.

    Raises OSError if the file is gone or no app can be started for it.
    """
    if not path.exists():
        raise FileNotFoundError("The file is no longer there. It may have been moved or deleted.")

    if sys.platform == "win32":
        os.startfile(str(path))
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, str(path)])
