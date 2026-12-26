"""What to do when a different photo with the same name and date is already sorted."""
from dataclasses import dataclass
from pathlib import Path

NUMBER = "number"  # add (2), (3)... to the later photo
ASK = "ask"        # let the user name it
SKIP = "skip"      # leave it in its source folder


@dataclass
class NameConflict:
    source: Path       # the photo that needs a new name
    destination: Path  # where it would go, already taken by another photo
    numbered: Path     # the first free "name (2)" style path
