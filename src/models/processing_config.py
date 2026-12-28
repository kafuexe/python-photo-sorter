from dataclasses import dataclass
from pathlib import Path

from .same_name import SKIP


@dataclass
class ProcessingConfig:
    input_dir: Path
    output_dir: Path
    date_format: str = "%Y/%m/%d"
    action: str = "copy"
    selected_extensions: list[str] = None
    handle_unknown: bool = True
    unknown_folder_name: str = ".unknown"
    dry_run: bool = False
    input_dirs: list[Path] = None  # every source folder; defaults to just input_dir
    same_name: str = SKIP  # see same_name.py
    ignore_patterns: list[str] = None
    folder_counts: dict[str, int] = None  # folders in each source at the last scan
    replace_corrupted: bool = False  # put a good copy in place of a corrupted sorted file

    def __post_init__(self):
        if self.selected_extensions is None:
            self.selected_extensions = []
        if self.ignore_patterns is None:
            self.ignore_patterns = []
        if self.folder_counts is None:
            self.folder_counts = {}
        self.input_dir = Path(self.input_dir)
        self.output_dir = Path(self.output_dir)
        self.input_dirs = [Path(d) for d in self.input_dirs or [self.input_dir]]

    def to_dict(self) -> dict:
        return {
            "input_dir": str(self.input_dir),
            "input_dirs": [str(d) for d in self.input_dirs],
            "output_dir": str(self.output_dir),
            "date_format": self.date_format,
            "selected_extensions": self.selected_extensions,
            "handle_unknown": self.handle_unknown,
            "unknown_folder_name": self.unknown_folder_name,
            "same_name": self.same_name,
            "ignore_patterns": self.ignore_patterns,
            "replace_corrupted": self.replace_corrupted,
        }

    @classmethod
    def from_dict(cls, data: dict, action: str = "copy") -> "ProcessingConfig":
        return cls(
            input_dir=Path(data.get("input_dir", "")),
            output_dir=Path(data.get("output_dir", "")),
            date_format=data.get("date_format", "%Y/%m/%d"),
            action=action,
            selected_extensions=data.get("selected_extensions", []),
            handle_unknown=data.get("handle_unknown", True),
            unknown_folder_name=data.get("unknown_folder_name", ".unknown"),
            input_dirs=data.get("input_dirs"),
            same_name=data.get("same_name", SKIP),
            ignore_patterns=data.get("ignore_patterns", []),
            replace_corrupted=data.get("replace_corrupted", False),
        )
