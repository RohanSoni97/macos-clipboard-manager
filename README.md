# macOS Clipboard Manager

Lightweight macOS clipboard manager built with Python 3. It watches copied text,
stores recent clipboard history, and lets you restore earlier entries with a
global shortcut.

## Features
- Tracks the latest `10` text clipboard entries.
- Uses `Command + Shift + V` to open clipboard history.
- Restores any selected item back to the active clipboard.
- Uses a macOS picker first and falls back to terminal input if needed.
- Works well with Apple Notes for reusing previously copied text.

## Requirements
- macOS
- Python 3
- `pynput`

Install the dependency:

```bash
pip install pynput
```

## Run

```bash
python3 clipboard_manager.py
```

## macOS Permissions

The hotkey listener needs Accessibility permission.

1. Run the script once.
2. Open `System Settings`.
3. Go to `Privacy & Security` > `Accessibility`.
4. Enable access for your terminal app, such as `Terminal` or `iTerm`.
5. Start the script again.

## How To Use In Notes

1. Start the script from Terminal.
2. Open Apple Notes.
3. Copy text with `Command + C` from Notes or any other app.
4. Keep copying more items as needed.
5. Press `Command + Shift + V` to open clipboard history.
6. Select the earlier item you want.
7. Paste it into Notes with `Command + V`.

## How It Works

1. The script reads the current clipboard on startup.
2. A background thread checks the clipboard every `0.5` seconds.
3. New non-empty text entries are added to the top of history.
4. Duplicate entries are moved to the top instead of stored twice.
5. Selecting an item from the picker writes it back to the clipboard.

## Notes
- Only text clipboard content is tracked.
- Clipboard history is stored in memory while the script is running.
- If the GUI picker does not open, the terminal fallback prompt is used.
