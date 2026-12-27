# Python Photo Sorter

A desktop app that organizes photos and videos into date-based folders using EXIF metadata.

## Features

- Sort photos and videos by date into customizable folder structures
- Multiple metadata backends (Pillow EXIF, ExifRead, PyExifTool)
- Supports many formats, picked by kind in the window:
  - Photos: JPG, JPEG, PNG, WebP, HEIC, HEIF, HIF, AVIF, TIF, TIFF, JP2
  - Camera RAW: ARW, CR2, CR3, DCR, DNG, KDC, NEF, ORF, PEF, RAF, RW2, RWL, SRW, X3F
  - Videos: MP4, M4V, MOV, AVI, MKV, WMV, FLV, 3GP, 3G2, WebM, MTS, M2TS
- Sort from a single source folder, or from a saved list of source folders
- When different photos share a name and date, add (2), (3)... to the one from the lower source, ask, or skip it
- Move or copy files; every copy is checked against the original, and a move removes the original only after that check
- Dry run preview; double-click a file in it to open it in your default app
- Ignore files whose name or folder matches any of a list of regular expressions
- Optionally replace corrupted files in the output folder with a good copy (off by default)
- Handles files without date data (moves to `.unknown` folder or skips)
- Customizable date format (e.g. `%Y/%m/%d` creates `2024/01/15/`)
- Auto-saves settings between sessions
- Operation logging — each move/copy creates a timestamped log with full file details
- Modern dark UI built with CustomTkinter
- Builds to a single shareable `.exe`

## Requirements

- Python 3.12+

## Installation

```bash
git clone <repo-url>
cd python-photo-sorter
pip install -r requirements.txt
```

## Usage

```bash
python -m src
```

## Building an Executable

```bash
pip install pyinstaller
build.bat
```

This produces `dist/PhotoSorter.exe` — a single file you can share. Config and logs are saved next to the exe.

## Testing

```bash
pytest tests/ -v
```

Tests also run automatically on push/PR via GitHub Actions.

## Project Structure

```
python-photo-sorter/
├── run.py                     # Entry point for PyInstaller
├── build.bat                  # Build script
├── photo_sorter.spec          # PyInstaller config
├── requirements.txt
├── src/
│   ├── __main__.py            # App entry point
│   ├── models/                # Data classes (FileResult, ProcessingConfig)
│   ├── handlers/              # Metadata extraction backends
│   ├── steps/                 # Pipeline steps (find, extract, resolve, execute)
│   ├── services/              # Config, processing, and log services
│   └── ui/                    # CustomTkinter UI
│       ├── app_window.py
│       ├── theme.py
│       ├── format_help_window.py
│       ├── assets/
│       └── widgets/
├── tests/
│   ├── models/
│   ├── handlers/
│   ├── services/
│   ├── steps/
│   └── test_e2e.py
└── .github/workflows/tests.yml
```

## Configuration

Settings are stored in `config.json` (created automatically on first run). Each move/copy operation writes a log file to the `move-log/` folder with the timestamp, settings, and status of every file processed.

### Ignoring Files

**Ignore Files...** in the options takes a list of regular expressions, one per row. A file that matches any of them is left where it is.

- A pattern is looked for in the file name: `^IMG_` ignores names that start with `IMG_`, in any folder.
- A pattern with a `/` is looked for in the path below the source folder: `thumbnails/` ignores everything in folders called `thumbnails`.
- Upper and lower case count as the same.
- Nothing is sorted while a pattern is invalid.

### Replacing Corrupted Files

Add the folder with the good copies as a source, tick **Replace corrupted files with a good copy**, and sort as usual. A good copy takes the place of a corrupted file that has the same name in the same date folder.

- A file of any type is corrupted when it is empty or holds only zeros. JPG, PNG, WebP, AVIF and TIFF files are also corrupted when they cannot be decoded, such as when they are cut off.
- A corrupted copy never replaces anything.
- A corrupted file that still holds some data is moved to the `.corrupted` folder in the output folder, in case it is a different photo with the same name.
- A dry run shows what would be replaced.

### Date Format Codes

| Code | Description    | Example   |
|------|----------------|-----------|
| %Y   | Full year      | 2024      |
| %m   | Month          | 01        |
| %d   | Day            | 15        |
| %H   | Hour (24h)     | 14        |
| %M   | Minute         | 30        |
| %B   | Month name     | December  |
| %A   | Weekday name   | Wednesday |

Slashes in the format create subfolders. For example `%Y/%m/%d` creates `2024/01/15/`.

## License

MIT License
