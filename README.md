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
- Simple view by default (folders, Dry Run, Move, Copy); the **Advanced** switch at the top right shows every setting. Settings changed there still apply in the simple view, which lists them
- A new install starts with JPG, JPEG, HEIC, PNG, WebP, TIF, TIFF and every video type ticked
- Move or copy files; every copy is checked against the original, and a move removes the original only after that check
- Dry run preview; double-click a file in it to open it in your default app
- Ignore files whose name or folder matches any of a list of regular expressions
- Optionally replace corrupted files in the output folder with a good copy (off by default)
- Handles files without date data (moves to `.unknown` folder or skips)
- Customizable date format (e.g. `%Y/%m/%d` creates `2024/01/15/`)
- Auto-saves settings between sessions
- Operation logging — each move/copy creates a timestamped log with full file details
- Review photos in the output folder one by one, with suggestions that learn from what you reject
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

### Reviewing photos

**Review Photos**, in the advanced view, shows the pictures in the output folder one at a time.

| Key | Action |
|-----|--------|
| ← | Reject |
| → | Keep |
| ↑ | Skip: neither kept nor rejected, and nothing is learned from it |
| ↓ or Backspace | Go back, to change an earlier choice |

After you keep or reject 10 photos, at least 2 of each, the app compares the other photos with
your choices, by how they look and by their metadata, and shows likely rejects first. The top of
the window shows how many photos are rejected so far and an estimate of the final number, both
with their size. From 20 choices on it also shows how good the guesses are, by guessing your own
choices without looking at them: how many it gets right, and how many of your rejects it finds.

The score uses how a photo looks, including how blurry it is, its metadata, and its type: dark or
blank, dark and blurry (as when taken in a pocket), screenshot, document, from a messaging app, camera photo, or other. One photo in four, at a random moment, is one that
you are unlikely to reject, so that the app keeps learning about all kinds of photos.

Click the path below a photo to open the folder it is in. This also works when a photo is shown
large from the gallery or the graph.

**Gallery** shows the photos without a choice side by side, likeliest rejects first. The filter at
its top shows the rejected, kept or skipped photos instead. A left-click
rejects a photo, a right-click keeps it, Ctrl and a right-click skip it, and the same click again takes the choice back. A
middle-click shows the photo larger, until the next click anywhere. Ctrl and the
mouse wheel, or the slider, change the size of the photos.
**Sort again** updates the order. **Select several** lets you select photos with a click, or a
range with Shift-click, or all of them with **Select all**, and then reject or keep them all at once.

**Similar shots**, also in the filter, puts copies, bursts and retakes of the same thing together,
with the sharpest first. The button above each group keeps that one and rejects the others that
have no choice yet; nothing is rejected until you click. Rejecting a photo here does not teach the
app that you dislike photos like it.

**Graph** shows the same photos as linked dots, from green (likely kept) to red (likely rejected).
Photos with similar metadata are linked and lie together. Hold the pointer over a dot to see which
photo it is. Drag with the right button to move, and use the mouse wheel to zoom.

To choose, click a dot: the photo opens with buttons to reject, skip or keep it, and the arrow keys
work too. For many photos at once, drag a box around dots or circles with the left button, or click
a circle, and then click **Open in Gallery**. The gallery then shows only those photos, until you
click **Show all photos** there.

- **Photos** has one dot per photo. Links between photos you will likely keep are thicker, and a
  photo is larger the more of them it has. Links to likely rejects make it smaller. A white ring
  means that you chose, and gray that the chance is not known. Of a folder with more than 30,000
  photos, it shows 30,000 picked at random. With many photos the graph is larger than the window;
  **Show all** fits it in.
- **Groups** has one circle per picture type and top folder, with its number of photos and average
  chance. Click a circle to see only its photos.

Nothing is removed while you choose. Only the photos you rejected yourself are affected by
**Move rejected** and **Delete rejected**; deleting asks first and is permanent.

Choices are saved in a `.photo_sorter` folder inside the output folder, so you can stop and
continue later. Camera RAW files and videos are not shown.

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

**Ignore Files...**, in the advanced view, takes a list of regular expressions, one per row. A file that matches any of them is left where it is.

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
