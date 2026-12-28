"""Uses the app as a person does: finds things by the text on them, clicks and types."""
import time
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

CLICKABLE = (ctk.CTkButton, ctk.CTkCheckBox, ctk.CTkSwitch)
TIMEOUT = 10


def children_of(widget):
    """From bottom to top. CTkFrame's own winfo_children leaves one out."""
    return tk.Misc.winfo_children(widget)


def text_on(widget) -> str:
    # A label that follows a variable only has its text in the Tk label inside it.
    inside = widget._label if isinstance(widget, ctk.CTkLabel) else widget
    return str(inside.cget("text"))


def widgets_in(widget):
    """Everything showing in this window, leaving out other windows."""
    for child in children_of(widget):
        if not isinstance(child, tk.Toplevel) and child.winfo_ismapped():
            yield child
            yield from widgets_in(child)


def widget_at(widget, x, y):
    """The topmost widget of this window at a point on the screen.

    Unlike winfo_containing, this does not see windows of other programs.
    """
    for child in reversed(children_of(widget)):  # Tk lists them from bottom to top
        if isinstance(child, tk.Toplevel) or not child.winfo_ismapped():
            continue
        left, top = child.winfo_rootx(), child.winfo_rooty()
        if left <= x < left + child.winfo_width() and top <= y < top + child.winfo_height():
            return widget_at(child, x, y)
    return widget


def is_inside(widget, outer) -> bool:
    return str(widget) == str(outer) or str(widget).startswith(f"{outer}.")


class Person:
    def __init__(self, app, monkeypatch):
        self.app = app
        self.window = app         # the window being used
        self.messages = []        # (kind, text) of every message box that was shown
        self.answer = True        # to yes/no questions
        self.folders = []         # picked in turn when a folder is asked for

        for kind in ("showinfo", "showwarning", "showerror"):
            monkeypatch.setattr(messagebox, kind, self._message(kind, lambda: "ok"))
        monkeypatch.setattr(messagebox, "askyesno", self._message("askyesno", lambda: self.answer))
        monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(self.folders.pop(0)))

    def _message(self, kind, reply):
        def show(title, text, **_options):
            self.messages.append((kind, text))
            return reply()
        return show

    # ── Looking ────────────────────────────────────────────────

    def find(self, text, kinds=CLICKABLE):
        """The one widget in view that shows this text."""
        self.window.update()
        found = [w for w in widgets_in(self.window) if isinstance(w, kinds)
                 and text_on(w) == text and self._is_on_top(w)]
        assert len(found) == 1, f"{len(found)} widgets say {text!r}"
        return found[0]

    def _is_on_top(self, widget) -> bool:
        x = widget.winfo_rootx() + widget.winfo_width() // 2
        y = widget.winfo_rooty() + widget.winfo_height() // 2
        return is_inside(widget_at(self.window, x, y), widget)

    def sees(self, text) -> bool:
        """Whether the text shows anywhere in the window."""
        self.window.update()
        kinds = (*CLICKABLE, ctk.CTkLabel)
        return any(text in text_on(w) for w in widgets_in(self.window) if isinstance(w, kinds))

    def can_click(self, text) -> bool:
        return self.find(text).cget("state") != tk.DISABLED

    def last_message(self):
        return self.messages[-1]

    # ── Doing ──────────────────────────────────────────────────

    def click(self, text, beside=None):
        """Click the button, checkbox or switch with this text. beside names its row."""
        widget = self.find(text) if beside is None else self._on_row(beside, text)
        assert widget.cget("state") != tk.DISABLED, f"{text!r} is greyed out"
        self.click_on(widget)

    def click_on(self, widget, times=1):
        self.window.update()
        self.click_at(widget, widget.winfo_width() // 2, widget.winfo_height() // 2, times)

    def click_at(self, widget, x, y, times=1):
        x, y = widget.winfo_rootx() + x, widget.winfo_rooty() + y
        target = widget_at(self.window, x, y)
        assert is_inside(target, widget), f"{widget} is covered by {target}"
        at = {"x": x - target.winfo_rootx(), "y": y - target.winfo_rooty()}
        for _ in range(times):
            target.event_generate("<Enter>", **at)
            target.event_generate("<ButtonPress-1>", **at)
            if target.winfo_exists():
                # The real mouse is elsewhere, so Tk may have said that it left.
                target.event_generate("<Enter>", **at)
                target.event_generate("<ButtonRelease-1>", **at)

    def type_into(self, entry, text):
        """Click a text field, clear it and type."""
        self.click_on(entry)
        field = entry._entry
        field.focus_force()
        self.window.update()
        field.event_generate("<Control-slash>")  # select all
        field.event_generate("<BackSpace>")
        for character in text:
            field.event_generate("<Key>", keysym=KEYSYMS.get(character, character))
        self.window.update()
        assert entry.get() == text

    def fields(self):
        """The text fields showing, from top to bottom."""
        self.window.update()
        found = [w for w in widgets_in(self.window) if isinstance(w, ctk.CTkEntry)]
        return sorted(found, key=lambda w: w.winfo_rooty())

    def field_with(self, text):
        [field] = [w for w in self.fields() if w.get() == text]
        return field

    def field_beside(self, label):
        return self._on_row(label, None)

    def _on_row(self, label, text):
        label = self.find(label, ctk.CTkLabel)
        middle = label.winfo_rooty() + label.winfo_height() // 2
        kinds = ctk.CTkEntry if text is None else CLICKABLE
        found = [w for w in widgets_in(self.window)
                 if isinstance(w, kinds) and (text is None or text_on(w) == text)
                 and w.winfo_rooty() <= middle < w.winfo_rooty() + w.winfo_height()]
        assert len(found) == 1, f"{len(found)} matches beside {label.cget('text')!r}"
        return found[0]

    def press(self, key):
        self.window.focus_force()
        self.window.update()
        self.window.event_generate(f"<{key}>")

    def close(self):
        """Click the X of the window."""
        self.window.tk.eval(self.window.protocol("WM_DELETE_WINDOW"))

    # ── Waiting and changing windows ───────────────────────────

    def wait_until(self, condition):
        """Let the app run until condition() is true."""
        deadline = time.monotonic() + TIMEOUT

        def check():
            if condition() or time.monotonic() > deadline:
                self.app.quit()
            else:
                self.app.after(10, check)
        self.app.after(0, check)
        self.app.mainloop()
        assert condition(), f"timed out; messages so far: {self.messages}"

    def is_open(self, window) -> bool:
        try:
            return bool(window.winfo_exists())
        except tk.TclError:  # the whole program has ended
            return False

    def wait_until_closed(self):
        """Let the app run until it closes itself."""
        timer = self.app.after(TIMEOUT * 1000, self.app.quit)
        self.app.mainloop()
        assert not self.is_open(self.app), f"{timer}: still open; messages so far: {self.messages}"

    def open_window(self, title):
        """The open window whose title starts with this, or None."""
        return next((w for w in self.app.winfo_children()
                     if isinstance(w, tk.Toplevel) and w.winfo_viewable() and w.title().startswith(title)), None)

    def go_to(self, title):
        self.wait_until(lambda: self.open_window(title))
        self.window = self.open_window(title)

    def go_back_to_app(self):
        self.window = self.app


KEYSYMS = {
    " ": "space", "/": "slash", "\\": "backslash", "%": "percent", "-": "minus", "_": "underscore",
    ".": "period", "^": "asciicircum", "(": "parenleft", ")": "parenright", ":": "colon",
    "*": "asterisk", "+": "plus", "$": "dollar", "[": "bracketleft", "]": "bracketright",
}
