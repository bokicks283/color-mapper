"""gui.py - the tkinter editor window (`colormask-mapper-gui`, or double-click the .exe).

How this fits in
----------------
The GUI is a *view* on top of :class:`core.ColorMaskProject`. Every button
calls one project method (``merge_groups``, ``split_group``, ...) and then
:meth:`App.refresh` redraws everything from the project's current state.
Keeping "state lives in the project, the GUI only displays it" makes the GUI
simple: there is never a second copy of the data that could get out of sync.

tkinter in 60 seconds
---------------------
* ``tk.Tk()`` creates the main window. ``root.mainloop()`` starts the
  *event loop*: tkinter waits for clicks/keys and calls your functions
  ("callbacks") when they happen. Your code never "runs in a loop" itself.
* Widgets (``ttk.Button``, ``ttk.Label``, ``tk.Canvas`` ...) are created with
  a parent, then placed with a *geometry manager*: ``pack`` (stack along a
  side) or ``grid`` (rows/columns). We use both.
* ``tk.StringVar`` / ``IntVar`` / ``BooleanVar`` are observable values that
  widgets can bind to: change the var and the widget updates, and vice versa.
* tkinter is **not thread-safe**: only the main thread may touch widgets.
  Background work (the update check) runs in a thread and hands its result
  back with ``root.after(0, callback)``, which schedules the callback on the
  main thread.
* ``ImageTk.PhotoImage`` objects must be kept referenced in Python (we store
  them on ``self``). If one is garbage-collected the image silently
  disappears from the canvas - a classic tkinter gotcha.
"""

from __future__ import annotations

import sys
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image, ImageTk

from . import APP_NAME, GITHUB_REPO, __version__, palette, updater
from .core import MAX_GROUPS, PROJECT_SUFFIX, ColorMaskProject, Settings

PREVIEW_BOX = 360          # each preview fits in this many pixels (at "Fit")
SWATCH = 14                # size of one member-color square in a group row
MAX_SWATCHES = 40          # member squares shown per row (most-used first)
ZOOMS = ["Fit", "1x", "2x", "4x", "8x"]
IMAGE_TYPES = [("Images", "*.png *.tga *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"), ("All files", "*.*")]


def _hex(rgb) -> str:
    """Tk accepts colors as '#RRGGBB' strings."""
    return "#" + palette.rgb_to_hex(rgb)


def _checkerboard(w: int, h: int, cell: int = 8) -> Image.Image:
    """Grey checkerboard used behind transparent pixels in the previews."""
    y, x = np.indices((h, w))                      # row/column number of every pixel
    light = ((x // cell + y // cell) % 2).astype(bool)
    arr = np.where(light[..., None], 200, 150).astype(np.uint8).repeat(3, axis=2)
    return Image.fromarray(arr, "RGB")


class App:
    """The whole editor window. One instance per running program."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.project: ColorMaskProject | None = None
        self.selected: int | None = None           # selected group index
        self.undo_stack: list = []
        self._photos: list[ImageTk.PhotoImage] = []  # keep references (see docstring)

        root.title(f"{APP_NAME} {__version__}")
        root.geometry("1220x820")
        root.minsize(900, 600)

        # Tk variables bound to the toolbar widgets.
        self.k_var = tk.IntVar(value=8)
        self.detail_var = tk.DoubleVar(value=1.0)   # Settings.detail_balance
        self.alpha_var = tk.IntVar(value=8)
        self.ignore_alpha_var = tk.BooleanVar(value=False)
        self.zoom_var = tk.StringVar(value="Fit")
        self.status_var = tk.StringVar(value="Open an image to start (File > Open image, or Ctrl+O).")

        self._build_menu()
        self._build_toolbar()
        self._build_previews()
        self._build_group_panel()
        ttk.Label(root, textvariable=self.status_var, anchor="w", relief="sunken",
                  padding=(6, 2)).pack(side="bottom", fill="x")

        # Keyboard shortcuts. "<Control-o>" is Tk's name for Ctrl+O.
        root.bind("<Control-o>", lambda e: self.open_image())
        root.bind("<Control-s>", lambda e: self.export())
        root.bind("<Control-z>", lambda e: self.undo())

        # Check for updates in the background 1.5 s after startup.
        root.after(1500, lambda: self.check_updates(quiet=True))

    @property
    def proj(self) -> ColorMaskProject:
        """The open project, for code that only runs once an image is open.

        Typing note: ``self.project`` is ``ColorMaskProject | None`` (None
        before the first image is opened). A type checker therefore flags
        every ``self.project.something`` as "might be None". An
        ``if self.project:`` check fixes that *inside the same function*, but
        not inside lambdas or helpers that run later. This property states
        the assumption once: the ``assert`` both *narrows* the type for the
        checker (after it, the value can't be None) and fails loudly with a
        clear message if the assumption is ever wrong at runtime.
        """
        assert self.project is not None, "no image is open"
        return self.project

    # ------------------------------------------------------------------ UI --

    def _build_menu(self) -> None:
        bar = tk.Menu(self.root)
        file_menu = tk.Menu(bar, tearoff=False)  # tearoff=False removes the dashed line
        file_menu.add_command(label="Open image...", accelerator="Ctrl+O", command=self.open_image)
        file_menu.add_command(label="Load project...", command=self.load_project)
        file_menu.add_separator()
        file_menu.add_command(label="Export mask + colors...", accelerator="Ctrl+S", command=self.export)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.destroy)
        bar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(bar, tearoff=False)
        edit_menu.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
        bar.add_cascade(label="Edit", menu=edit_menu)

        help_menu = tk.Menu(bar, tearoff=False)
        help_menu.add_command(label="How to use", command=self.show_help)
        help_menu.add_command(label="Check for updates", command=lambda: self.check_updates(quiet=False))
        help_menu.add_command(label="About", command=self.show_about)
        bar.add_cascade(label="Help", menu=help_menu)
        self.root.config(menu=bar)

    def _build_toolbar(self) -> None:
        tb = ttk.Frame(self.root, padding=6)
        tb.pack(side="top", fill="x")
        ttk.Button(tb, text="Open image", command=self.open_image).pack(side="left")
        ttk.Button(tb, text="Export", command=self.export).pack(side="left", padx=(4, 16))

        ttk.Label(tb, text="Groups:").pack(side="left")
        ttk.Spinbox(tb, from_=1, to=MAX_GROUPS, width=3, textvariable=self.k_var,
                    state="readonly").pack(side="left", padx=2)
        ttk.Button(tb, text="Auto group", command=self.auto_group).pack(side="left", padx=(2, 10))

        # Detail <-> Accuracy slider (Settings.detail_balance). The classic
        # tk.Scale is used instead of ttk.Scale because it supports
        # `resolution` (snap to 0.25 steps) and shows its value.
        ttk.Label(tb, text="Detail").pack(side="left")
        detail = tk.Scale(tb, from_=0.0, to=4.0, resolution=0.25, orient="horizontal",
                          length=110, showvalue=True, variable=self.detail_var,
                          highlightthickness=0)
        detail.pack(side="left", padx=2)
        # Re-group when the user lets go of the slider, not on every pixel
        # of movement (grouping a big texture takes a moment).
        detail.bind("<ButtonRelease-1>", lambda e: self.auto_group())
        ttk.Label(tb, text="Accuracy").pack(side="left", padx=(0, 16))

        ttk.Label(tb, text="Alpha threshold:").pack(side="left")
        self.alpha_spin = ttk.Spinbox(tb, from_=0, to=255, width=4, textvariable=self.alpha_var,
                                      command=self.alpha_changed)
        self.alpha_spin.pack(side="left", padx=2)
        # Typing a number + Enter (or leaving the box) also applies it.
        self.alpha_spin.bind("<Return>", lambda e: self.alpha_changed())
        self.alpha_spin.bind("<FocusOut>", lambda e: self.alpha_changed())
        ttk.Checkbutton(tb, text="Ignore alpha", variable=self.ignore_alpha_var,
                        command=self.alpha_changed).pack(side="left", padx=(6, 16))

        ttk.Label(tb, text="Zoom:").pack(side="left")
        zoom = ttk.Combobox(tb, values=ZOOMS, width=5, textvariable=self.zoom_var, state="readonly")
        zoom.pack(side="left", padx=2)
        # Comboboxes fire a virtual event when the user picks an item.
        zoom.bind("<<ComboboxSelected>>", lambda e: self.refresh_previews())

    def _build_previews(self) -> None:
        """Three canvases (original / mask / reconstruction) sharing one pair
        of scrollbars, so zoomed views always show the same area."""
        frame = ttk.Frame(self.root, padding=(6, 0))
        frame.pack(side="top", fill="both", expand=True)
        titles = ["Original  (click: select group, right-click: move color)",
                  "Mask (what you import)", "Reconstruction (look in UE)"]
        self.canvases: list[tk.Canvas] = []
        for col, title in enumerate(titles):
            ttk.Label(frame, text=title).grid(row=0, column=col, sticky="w")
            c = tk.Canvas(frame, width=PREVIEW_BOX, height=PREVIEW_BOX, bg="#2b2b2b",
                          highlightthickness=0)
            c.grid(row=1, column=col, sticky="nsew", padx=2)
            # Clicks on any preview map back to image pixels.
            c.bind("<Button-1>", lambda e, c=c: self.on_preview_click(c, e, move=False))
            c.bind("<Button-3>", lambda e, c=c: self.on_preview_click(c, e, move=True))
            self.canvases.append(c)
            frame.columnconfigure(col, weight=1)
        frame.rowconfigure(1, weight=1)

        # One scrollbar drives all three canvases via _scroll_all.
        self.hbar = ttk.Scrollbar(frame, orient="horizontal", command=lambda *a: self._scroll_all("x", *a))
        self.vbar = ttk.Scrollbar(frame, orient="vertical", command=lambda *a: self._scroll_all("y", *a))
        self.hbar.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.vbar.grid(row=1, column=3, sticky="ns")
        # The first canvas reports its scroll position to the scrollbars.
        self.canvases[0].config(xscrollcommand=self.hbar.set, yscrollcommand=self.vbar.set)

    def _scroll_all(self, axis: str, *args) -> None:
        for c in self.canvases:
            (c.xview if axis == "x" else c.yview)(*args)

    def _build_group_panel(self) -> None:
        """A scrollable list of group rows.

        tkinter has no scrollable frame widget, so we use the standard
        recipe: put a Frame *inside* a Canvas (create_window) and let the
        canvas scroll. Whenever the inner frame changes size we update the
        canvas's scrollregion.
        """
        outer = ttk.LabelFrame(self.root, text="Groups  (one row per material slot)", padding=4)
        outer.pack(side="bottom", fill="x", padx=6, pady=4)
        self.group_canvas = tk.Canvas(outer, height=290, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=self.group_canvas.yview)
        self.group_canvas.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.group_canvas.pack(side="left", fill="both", expand=True)
        self.rows_frame = ttk.Frame(self.group_canvas)
        self.group_canvas.create_window((0, 0), window=self.rows_frame, anchor="nw")
        self.rows_frame.bind("<Configure>", lambda e: self.group_canvas.config(
            scrollregion=self.group_canvas.bbox("all")))

    # ------------------------------------------------------------ actions --

    def _push_undo(self) -> None:
        """Remember the current mapping so Ctrl+Z can restore it."""
        if self.project:
            self.undo_stack.append(self.project.snapshot())
            del self.undo_stack[:-50]          # keep the last 50 steps only

    def _edit(self, fn, *args) -> None:
        """Run one editing operation with undo + error handling + refresh.

        All buttons go through here, so every edit is undoable and any
        ValueError from the core (e.g. "all 8 slots in use") becomes a
        friendly message instead of a crash.
        """
        if not self.project:
            return
        self._push_undo()
        try:
            fn(*args)
        except ValueError as exc:
            self.undo_stack.pop()
            messagebox.showinfo(APP_NAME, str(exc))
            return
        self.refresh()

    def undo(self) -> None:
        if self.project and self.undo_stack:
            self.project.restore(self.undo_stack.pop())
            self.selected = None
            self.refresh()
            self.status_var.set("Undone.")

    def open_image(self, path: str | Path | None = None) -> None:
        path = path or filedialog.askopenfilename(title="Open texture", filetypes=IMAGE_TYPES)
        if not path:
            return                              # user cancelled the dialog
        settings = Settings(k=self.k_var.get(), alpha_threshold=self._alpha_value(),
                            ignore_alpha=self.ignore_alpha_var.get(),
                            detail_balance=self.detail_var.get())
        try:
            self.root.config(cursor="watch")    # busy cursor while we analyse
            self.root.update_idletasks()
            self.project = ColorMaskProject.from_file(path, settings)
            self.project.auto_group()
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not open {path}:\n{exc}")
            return
        finally:
            self.root.config(cursor="")
        self.undo_stack.clear()
        self.selected = None
        self.refresh()

    def load_project(self) -> None:
        """Open a .cmproj.json. Uses its source image if it still exists,
        otherwise applies it to the open image (or asks for one)."""
        path = filedialog.askopenfilename(title="Load project",
                                          filetypes=[("ColorMask project", "*" + PROJECT_SUFFIX),
                                                     ("JSON", "*.json")])
        if not path:
            return
        import json
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        src = data.get("source")
        if src and Path(src).exists():
            self.open_image(src)
        elif not self.project:
            messagebox.showinfo(APP_NAME, "The project's source image wasn't found. Pick the image to apply it to.")
            self.open_image()
        if not self.project:
            return
        self._push_undo()
        missing = self.project.apply_project(data)
        self._sync_settings_from_project()
        self.selected = None
        self.refresh()
        self.status_var.set(f"Project applied. {missing} colors not in the project were matched to the nearest group.")

    def export(self) -> None:
        if not self.project:
            return
        out = filedialog.askdirectory(title="Export to folder",
                                      initialdir=str(self.project.source_path.parent)
                                      if self.project.source_path else None)
        if not out:
            return
        try:
            paths = self.project.export(out, save_project=True, save_reconstruction=True)
        except (ValueError, OSError) as exc:     # e.g. BMP can't hold transparency
            messagebox.showerror(APP_NAME, f"Export failed:\n{exc}")
            return
        self.status_var.set(f"Exported {len(paths)} files to {out}")
        messagebox.showinfo(APP_NAME, "Exported:\n" + "\n".join(p.name for p in paths.values()) +
                            "\n\nOpen the _colors.txt file for the hex values to paste into the material.")

    def auto_group(self) -> None:
        if self.project:
            self.selected = None
            self._edit(self.project.auto_group, self.k_var.get(), self.detail_var.get())

    def _alpha_value(self) -> int:
        try:
            return max(0, min(255, int(self.alpha_var.get())))
        except (tk.TclError, ValueError):       # box is empty / not a number
            return 8

    def alpha_changed(self) -> None:
        """Apply alpha settings. The threshold box is disabled while
        'Ignore alpha' is ticked, since the threshold doesn't apply then."""
        ignore = self.ignore_alpha_var.get()
        self.alpha_spin.config(state="disabled" if ignore else "normal")
        if self.project:
            self.project.set_alpha_options(self._alpha_value(), ignore)
            self.refresh()

    def _sync_settings_from_project(self) -> None:
        s = self.proj.settings
        self.k_var.set(s.k)
        self.detail_var.set(s.detail_balance)
        self.alpha_var.set(s.alpha_threshold)
        self.ignore_alpha_var.set(s.ignore_alpha)
        self.alpha_spin.config(state="disabled" if s.ignore_alpha else "normal")

    # --------------------------------------------------------- previews --

    def _scale(self) -> float:
        """Current preview scale factor (image px -> screen px)."""
        z = self.zoom_var.get()
        if z == "Fit":
            p = self.proj
            return min(PREVIEW_BOX / p.width, PREVIEW_BOX / p.height)
        return float(z.rstrip("x"))

    def refresh(self) -> None:
        """Redraw everything from the project state."""
        self.refresh_previews()
        self.refresh_groups()
        p = self.project
        if p:
            name = p.source_path.name if p.source_path else "image"
            # The fidelity numbers update after every edit, so you can see
            # whether a merge/split/move cost detail or accuracy.
            self.status_var.set(f"{name}: {p.width}x{p.height}, {len(p.colors):,} unique colors, "
                                f"{p.num_groups}/8 slots used.  {p.fidelity_text()}.  Ctrl+Z undoes edits.")

    def refresh_previews(self) -> None:
        if not self.project:
            return
        p = self.project
        mask = p.render_mask()
        if self.selected is not None:
            mask = self._highlight(mask, self.selected)
        images = [Image.fromarray(p.rgba, "RGBA"), mask, p.render_reconstruction()]

        scale = self._scale()
        size = (max(1, round(p.width * scale)), max(1, round(p.height * scale)))
        board = _checkerboard(*size)
        self._photos.clear()
        for canvas, img in zip(self.canvases, images):
            # NEAREST keeps hard pixel edges (no blurring) - you see real pixels.
            img = img.resize(size, Image.Resampling.NEAREST)
            shown = board.copy()
            shown.paste(img, (0, 0), img)       # 3rd arg = use img's alpha as paste mask
            photo = ImageTk.PhotoImage(shown)
            self._photos.append(photo)          # keep alive!
            canvas.delete("all")
            canvas.create_image(0, 0, image=photo, anchor="nw")
            canvas.config(scrollregion=(0, 0, size[0], size[1]))

    def _highlight(self, mask: Image.Image, g: int) -> Image.Image:
        """Darken every group except ``g`` so the selection stands out."""
        arr = np.asarray(mask).copy()
        others = (self.proj.labels[self.proj.inverse] != g).reshape(arr.shape[:2])
        arr[others, :3] = (arr[others, :3] * 0.25).astype(np.uint8)
        return Image.fromarray(arr, "RGBA")

    def _event_to_pixel(self, canvas: tk.Canvas, event) -> tuple[int, int] | None:
        """Convert a click position on a canvas to image pixel coordinates."""
        # canvasx/canvasy add the current scroll offset to the window position.
        x = int(canvas.canvasx(event.x) / self._scale())
        y = int(canvas.canvasy(event.y) / self._scale())
        p = self.proj
        if 0 <= x < p.width and 0 <= y < p.height:
            return x, y
        return None

    def on_preview_click(self, canvas: tk.Canvas, event, move: bool) -> None:
        if not self.project:
            return
        pos = self._event_to_pixel(canvas, event)
        if pos is None:
            return
        x, y = pos
        color_idx = int(self.project.inverse[y * self.project.width + x])
        if move:
            self._color_menu(color_idx, event)
        else:
            self.select_group(self.project.group_at_pixel(x, y))

    def select_group(self, g: int | None) -> None:
        self.selected = None if g == self.selected else g   # click again to clear
        self.refresh()

    # ------------------------------------------------------------ groups --

    def refresh_groups(self) -> None:
        """Rebuild the group rows. Simple approach: destroy and recreate all
        rows; with at most 8 rows that's instant and avoids tricky updates."""
        for child in self.rows_frame.winfo_children():
            child.destroy()
        if not self.project:
            return
        p = self.project
        slot_labels = [f"{k} - {palette.SLOT_NAMES[k]}" for k in palette.SLOT_KEYS]

        header = ttk.Frame(self.rows_frame)
        header.pack(fill="x")
        for text, width in [("Slot", 16), ("Color", 6), ("Hex (copy)", 10), ("Coverage", 9),
                            ("Actions", 26), ("Original colors in this group (right-click one to move it)", 0)]:
            # width="" means "natural width"; None isn't an allowed value for Tk options.
            ttk.Label(header, text=text, width=width or "", foreground="#555").pack(side="left", padx=2)

        for info in p.groups():
            g = info.index
            bg = "#cfe3ff" if g == self.selected else None
            row = tk.Frame(self.rows_frame, bg=bg or self.rows_frame.winfo_toplevel().cget("bg"), pady=2)
            row.pack(fill="x")

            # Slot dropdown. Choosing a slot another group uses swaps them.
            slot_var = tk.StringVar(value=slot_labels[palette.SLOT_KEYS.index(info.slot)])
            combo = ttk.Combobox(row, values=slot_labels, textvariable=slot_var, width=13, state="readonly")
            combo.pack(side="left", padx=2)
            combo.bind("<<ComboboxSelected>>",
                       lambda e, g=g, v=slot_var: self._edit(self.proj.set_slot, g, v.get()[0]))

            # Swatch: a tiny canvas showing the mask corner color + the group's color.
            sw = tk.Canvas(row, width=44, height=20, highlightthickness=1, highlightbackground="#888")
            sw.create_rectangle(0, 0, 14, 20, fill=_hex(palette.SLOT_RGB[info.slot]), width=0)
            sw.create_rectangle(14, 0, 44, 20, fill=_hex(info.rep_rgb), width=0)
            sw.pack(side="left", padx=4)
            sw.bind("<Button-1>", lambda e, g=g: self.select_group(g))

            # A read-only Entry (not a Label) so the hex can be selected + copied.
            hex_entry = ttk.Entry(row, width=9)
            hex_entry.insert(0, palette.rgb_to_hex(info.rep_rgb))
            hex_entry.config(state="readonly")
            hex_entry.pack(side="left", padx=2)

            ttk.Label(row, text=f"{info.coverage * 100:6.2f}%", width=8).pack(side="left", padx=2)

            ttk.Button(row, text="Select", width=6, command=lambda g=g: self.select_group(g)).pack(side="left")
            # Menubutton = a button that opens a dropdown menu.
            merge_btn = ttk.Menubutton(row, text="Merge into", width=10)
            merge_menu = tk.Menu(merge_btn, tearoff=False)
            for other in p.groups():
                if other.index != g:
                    merge_menu.add_command(
                        label=f"{other.slot} - #{palette.rgb_to_hex(other.rep_rgb)}",
                        command=lambda s=g, d=other.index: self._merge(s, d))
            merge_btn["menu"] = merge_menu
            merge_btn.pack(side="left", padx=2)
            ttk.Button(row, text="Split", width=5,
                       command=lambda g=g: self._edit(self.proj.split_group, g)).pack(side="left")

            self._member_strip(row, info).pack(side="left", padx=6)

    def _merge(self, src: int, dst: int) -> None:
        self.selected = None
        self._edit(self.proj.merge_groups, src, dst)

    def _member_strip(self, parent, info) -> tk.Canvas:
        """Little squares for the group's most-used original colors."""
        p = self.proj
        shown = info.member_idx[:MAX_SWATCHES]
        extra = len(info.member_idx) - len(shown)
        width = len(shown) * (SWATCH + 1) + (90 if extra else 0)
        strip = tk.Canvas(parent, width=width, height=SWATCH + 2, highlightthickness=0,
                          bg=parent.cget("bg"))
        for i, ci in enumerate(shown):
            x = i * (SWATCH + 1)
            # tags let us find which color a click hit.
            strip.create_rectangle(x, 1, x + SWATCH, SWATCH + 1, fill=_hex(p.colors[ci]),
                                   outline="#777", tags=(f"c{ci}",))
        if extra:
            strip.create_text(len(shown) * (SWATCH + 1) + 4, SWATCH // 2 + 1, anchor="w",
                              text=f"+{extra:,} more", fill="#555")

        def on_click(event):
            # find_closest returns a *tuple* of item ids; gettags wants one id.
            hit = strip.find_closest(event.x, event.y)
            if not hit:
                return
            tags = strip.gettags(hit[0])
            if tags and tags[0].startswith("c"):
                self._color_menu(int(tags[0][1:]), event)
        strip.bind("<Button-1>", on_click)
        strip.bind("<Button-3>", on_click)
        return strip

    def _color_menu(self, color_idx: int, event) -> None:
        """Pop-up menu for one original color: move it to another group or
        give it a group of its own."""
        p = self.proj
        current = int(p.labels[color_idx])
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label=f"#{palette.rgb_to_hex(p.colors[color_idx])}  "
                               f"({int(p.counts[color_idx]):,} px)", state="disabled")
        menu.add_separator()
        for other in p.groups():
            if other.index != current:
                menu.add_command(label=f"Move to {other.slot} (#{palette.rgb_to_hex(other.rep_rgb)})",
                                 command=lambda d=other.index: self._edit(p.move_color, color_idx, d))
        menu.add_command(label="Move to a new group",
                         state="normal" if p.num_groups < MAX_GROUPS else "disabled",
                         command=lambda: self._edit(p.new_group_from_colors, [color_idx]))
        # tk_popup shows the menu at screen coordinates.
        menu.tk_popup(event.x_root, event.y_root)

    # -------------------------------------------------------------- help --

    def check_updates(self, quiet: bool) -> None:
        """Ask GitHub for a newer release without freezing the window.

        The network call runs in a worker thread; its result comes back to the
        main thread through ``root.after`` (tkinter isn't thread-safe).
        """
        def worker():
            try:
                info, error = updater.check_for_update(), None
            except Exception as exc:
                info, error = None, exc
            self.root.after(0, lambda: self._update_result(info, error, quiet))
        # daemon=True: the thread won't keep the program alive on exit.
        threading.Thread(target=worker, daemon=True).start()

    def _update_result(self, info, error, quiet: bool) -> None:
        if info:
            if messagebox.askyesno(APP_NAME, f"Version {info.latest_version} is available "
                                             f"(you have {__version__}).\n\nOpen the download page?"):
                webbrowser.open(info.url)
        elif not quiet:
            if error:
                messagebox.showwarning(APP_NAME, f"Couldn't check for updates:\n{error}")
            else:
                messagebox.showinfo(APP_NAME, f"You're up to date ({__version__}).")

    def show_about(self) -> None:
        messagebox.showinfo(APP_NAME, f"{APP_NAME} {__version__}\n\n"
                            "Turns textures into 8-color RGBCMYWK material-ID masks.\n"
                            f"https://github.com/{GITHUB_REPO}")

    def show_help(self) -> None:
        messagebox.showinfo(APP_NAME, (
            "1. Open a texture. Colors are auto-grouped into up to 8 slots,\n"
            "   keeping neighboring colors (grain, borders) apart so detail survives.\n"
            "   The Detail/Accuracy slider sets that trade-off; the status bar shows\n"
            "   how much detail is kept and the color error (dE < 1 is invisible).\n"
            "2. Fix groups:\n"
            "   - Slot dropdown: pick which mask color a group uses (swaps if taken).\n"
            "   - Merge into: combine two groups.  Split: break a group in two.\n"
            "   - Right-click a color (preview or swatch strip) to move it.\n"
            "   - Click the preview to see which group a pixel belongs to.\n"
            "   - Ctrl+Z undoes.\n"
            "3. Export. Import the _mask.png into Unreal and paste each hex from\n"
            "   _colors.txt into the matching material parameter (RedColor, ...).\n"
            "4. The .cmproj.json saves your edits; reuse it with Load project or\n"
            "   the CLI's --mapping option."))


def main(argv: list[str] | None = None) -> None:
    """Start the GUI. An optional image path argument opens it right away."""
    argv = sys.argv[1:] if argv is None else argv
    root = tk.Tk()
    app = App(root)
    if argv:
        root.after(100, lambda: app.open_image(argv[0]))
    root.mainloop()


if __name__ == "__main__":
    main()
