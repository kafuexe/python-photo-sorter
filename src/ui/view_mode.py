import tkinter as tk


class ViewMode:
    """Which parts of the window show in the simple view and which in the advanced one.

    Everything shows in both views unless it is registered here. To put a new
    widget in one view only, lay it out with grid or pack as usual, then call
    advanced_only(widget) or simple_only(widget).
    """

    def __init__(self, advanced: bool = False):
        self._advanced = advanced
        self._widgets: list[tuple[tk.Widget, bool]] = []  # widget, shows in the advanced view
        self._packed: dict[tk.Widget, dict] = {}  # how to pack a hidden widget again

    @property
    def advanced(self) -> bool:
        return self._advanced

    def advanced_only(self, widget: tk.Widget) -> None:
        self._register(widget, in_advanced=True)

    def simple_only(self, widget: tk.Widget) -> None:
        self._register(widget, in_advanced=False)

    def set_advanced(self, advanced: bool) -> None:
        self._advanced = advanced
        for widget, in_advanced in self._widgets:
            self._apply(widget, in_advanced)

    def _register(self, widget: tk.Widget, in_advanced: bool) -> None:
        self._widgets.append((widget, in_advanced))
        self._apply(widget, in_advanced)

    def _apply(self, widget: tk.Widget, in_advanced: bool) -> None:
        manager = widget.winfo_manager()
        if in_advanced != self._advanced:
            if manager == "pack":
                self._packed[widget] = widget.pack_info()
                widget.pack_forget()
            elif manager == "grid":
                widget.grid_remove()
        elif not manager:
            if widget in self._packed:
                # pack_info is in screen pixels, so skip customtkinter's own scaling.
                tk.Pack.pack_configure(widget, self._packed.pop(widget))
            else:
                widget.grid()
