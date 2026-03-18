#!/usr/bin/env python3
"""Lightweight macOS clipboard manager.

Overview
--------
This script watches the macOS clipboard, keeps the most recent copied text
entries in memory, and lets you recall them with the global hotkey
``Command + Shift + V``.

How To Use With Notes App
-------------------------
1. Open Terminal and start the script:
   ``python3 clipboard_manager.py``
2. If macOS asks for permissions, grant Accessibility access to the terminal
   app or Python interpreter. The global hotkey will not work without it.
3. Open the Notes app and create a new note or open an existing note.
4. Copy any text from Notes or from another app with the normal copy shortcut
   ``Command + C``. Each copied text item is added to the clipboard history.
5. Continue copying more text snippets. The script stores up to the latest
   ``10`` text entries and keeps the newest item at the top.
6. When you want to reuse an older copied item inside Notes, press
   ``Command + Shift + V``.
7. A picker opens and shows the saved clipboard history. Select the item you
   want to restore.
8. The selected item is copied back into the active macOS clipboard.
9. Return to Notes and paste with ``Command + V``.
10. Repeat the process whenever you need to reinsert previously copied text in
    the same note or a different note.

What Happens Internally
-----------------------
- The script reads the current clipboard when it starts so the latest copied
  text is available immediately.
- A background watcher checks the clipboard every ``0.5`` seconds.
- New non-empty text values are normalized and stored in a short history list.
- Duplicate entries are moved to the top instead of being stored twice.
- Pressing the hotkey opens a macOS chooser via ``osascript``. If that fails,
  the script falls back to a terminal selection prompt.
- After you choose an entry, the script writes that text back to the system
  clipboard so Notes can paste it normally.

Notes App Workflow Example
--------------------------
1. Copy a paragraph from Safari.
2. Copy a checklist item from Messages.
3. In Notes, press ``Command + Shift + V``.
4. Pick the Safari paragraph from the history.
5. Press ``Command + V`` in Notes to paste it.
6. Press ``Command + Shift + V`` again, pick the checklist item, and paste it
   into Notes.
"""

import signal
import subprocess
import sys
import threading
import time
from typing import Dict, List, Optional, Sequence

from pynput import keyboard


HISTORY_LIMIT = 10
POLL_INTERVAL_SECONDS = 0.5
HOTKEY = "<cmd>+<shift>+v"


class ClipboardError(RuntimeError):
    """Raised when the clipboard cannot be accessed."""


class ClipboardBackend:
    def read_text(self) -> str:
        raise NotImplementedError

    def write_text(self, text: str) -> None:
        raise NotImplementedError


class MacClipboardBackend(ClipboardBackend):
    def read_text(self) -> str:
        for command in (
            ["pbpaste"],
            ["osascript", "-e", "return the clipboard as text"],
        ):
            try:
                result = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    text=True,
                )
            except OSError:
                continue
            if result.returncode == 0:
                return result.stdout
        raise ClipboardError("Unable to read the clipboard.")

    def write_text(self, text: str) -> None:
        try:
            result = subprocess.run(
                ["pbcopy"],
                check=False,
                input=text,
                text=True,
                capture_output=True,
            )
        except OSError as exc:
            raise ClipboardError("Unable to write to the clipboard.") from exc
        if result.returncode != 0:
            raise ClipboardError("Unable to write to the clipboard.")


class ClipboardManager:
    def __init__(self) -> None:
        self._clipboard = MacClipboardBackend()
        self._history: List[str] = []
        self._history_lock = threading.Lock()
        self._dialog_lock = threading.Lock()
        self._running = True
        self._last_clipboard = ""

        self._monitor_thread = threading.Thread(
            target=self._clipboard_watcher,
            name="clipboard-watcher",
            daemon=True,
        )
        self._hotkey_listener = keyboard.GlobalHotKeys({HOTKEY: self._on_hotkey_pressed})

    def start(self) -> None:
        self._initialize_history()
        self._monitor_thread.start()

        try:
            self._hotkey_listener.start()
            self._hotkey_listener.wait()
        except Exception as exc:
            raise RuntimeError(
                f"Unable to register the global hotkey {HOTKEY}. "
                "Grant Accessibility access to the terminal or Python app."
            ) from exc

        print(f"Clipboard manager running. Press {HOTKEY} to open history.")
        try:
            while self._running:
                time.sleep(0.2)
        finally:
            self.stop()

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        try:
            self._hotkey_listener.stop()
        except RuntimeError:
            pass

    def _initialize_history(self) -> None:
        try:
            initial = self._clipboard.read_text()
        except ClipboardError as exc:
            print(f"Clipboard unavailable at startup: {exc}", file=sys.stderr)
            initial = ""
        if initial:
            self._append_to_history(initial)
            self._last_clipboard = initial

    def _clipboard_watcher(self) -> None:
        while self._running:
            try:
                current = self._clipboard.read_text()
            except ClipboardError:
                time.sleep(POLL_INTERVAL_SECONDS)
                continue
            if current and current != self._last_clipboard:
                self._last_clipboard = current
                self._append_to_history(current)
            time.sleep(POLL_INTERVAL_SECONDS)

    def _append_to_history(self, item: str) -> None:
        normalized = item.rstrip("\n")
        if not normalized:
            return
        with self._history_lock:
            if self._history and self._history[0] == normalized:
                return
            if normalized in self._history:
                self._history.remove(normalized)
            self._history.insert(0, normalized)
            del self._history[HISTORY_LIMIT:]

    def _on_hotkey_pressed(self) -> None:
        if not self._dialog_lock.acquire(blocking=False):
            return
        threading.Thread(target=self._show_history_picker, daemon=True).start()

    def _show_history_picker(self) -> None:
        try:
            with self._history_lock:
                snapshot = list(self._history)

            if not snapshot:
                print("Clipboard history is empty.", file=sys.stderr)
                return

            selected_index = self._choose_index(snapshot)
            if selected_index is None:
                return
            self._recall_index(selected_index)
        finally:
            self._dialog_lock.release()

    def _choose_index(self, items: Sequence[str]) -> Optional[int]:
        options = self._build_choice_map(items)
        try:
            chosen_label = self._choose_with_osascript(list(options))
        except ClipboardError:
            chosen_label = self._choose_in_terminal(list(options))
        if chosen_label is None:
            return None
        return options.get(chosen_label)

    def _choose_with_osascript(self, labels: List[str]) -> Optional[str]:
        script = """
function run(argv) {
  var app = Application.currentApplication();
  app.includeStandardAdditions = true;
  var choice = app.chooseFromList(argv, {
    withPrompt: "Clipboard history",
    okButtonName: "Copy",
    cancelButtonName: "Cancel",
    multipleSelectionsAllowed: false,
    emptySelectionAllowed: false
  });
  if (!choice) {
    return "";
  }
  return choice[0];
}
"""
        try:
            result = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", script, *labels],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError as exc:
            raise ClipboardError("Unable to open the history picker.") from exc
        if result.returncode != 0:
            raise ClipboardError(result.stderr.strip() or "Unable to open the history picker.")
        choice = result.stdout.strip()
        return choice or None

    def _choose_in_terminal(self, labels: List[str]) -> Optional[str]:
        print("\nClipboard history:")
        for label in labels:
            print(f"  {label}")
        try:
            selection = input("Choose an item by number (1-0), or press Enter to cancel: ").strip()
        except EOFError:
            return None
        if not selection:
            return None
        if not selection.isdigit():
            print("Invalid selection.", file=sys.stderr)
            return None
        index = 9 if selection == "0" else int(selection) - 1
        if index < 0 or index >= len(labels):
            print("Selection out of range.", file=sys.stderr)
            return None
        return labels[index]

    def _build_choice_map(self, items: Sequence[str]) -> Dict[str, int]:
        choices: Dict[str, int] = {}
        for index, entry in enumerate(items):
            single_line = " ".join(entry.splitlines())
            if len(single_line) > 80:
                single_line = f"{single_line[:77]}..."
            prefix = str(index + 1) if index < 9 else "0"
            label = f"{prefix}. {single_line}"
            if label in choices:
                label = f"{label} [{index + 1}]"
            choices[label] = index
        return choices

    def _recall_index(self, index: int) -> None:
        with self._history_lock:
            if index < 0 or index >= len(self._history):
                return
            item = self._history[index]
            if index != 0:
                self._history.pop(index)
                self._history.insert(0, item)
        try:
            self._clipboard.write_text(item)
        except ClipboardError as exc:
            print(f"Unable to copy selection: {exc}", file=sys.stderr)
            return
        self._last_clipboard = item
        print("Copied selected entry to clipboard.")


def main() -> None:
    manager = ClipboardManager()

    def handle_signal(_signum, _frame) -> None:
        manager.stop()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        manager.start()
    except KeyboardInterrupt:
        manager.stop()
    except Exception as exc:  # pragma: no cover - guard unexpected failures
        print(f"Error: {exc}", file=sys.stderr)
        manager.stop()
        sys.exit(1)


if __name__ == "__main__":
    main()
