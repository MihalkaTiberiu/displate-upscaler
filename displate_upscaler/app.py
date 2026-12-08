"""Dark window for Displate Upscaler.

The packaged exe is windowed. Child programs are started with no console.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageOps, ImageTk

from displate_upscaler.batch import process_batch
from displate_upscaler.constants import MODELS, TILE_CHOICES
from displate_upscaler.engine import NcnnEngine, windows_subprocess_kwargs
from displate_upscaler.errors import Cancelled, UpscaleError
from displate_upscaler.files import collect_images
from displate_upscaler.paths import asset_path, default_engine_dir
from displate_upscaler.pipeline import JobOptions, plan_job, prepare_image, read_display_size
from displate_upscaler.settings import Settings, load_settings, parse_gpu, save_settings

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _HAS_DND = True
except Exception:
    DND_FILES = None
    TkinterDnD = None
    _HAS_DND = False

_BG = "#14171c"
_CARD = "#1c2129"
_CARD_2 = "#262c36"
_TEXT = "#f3f5f8"
_MUTED = "#a7b0bd"
_GOLD = "#e0a045"
_GOLD_DARK = "#b67d2c"
_WARN_BG = "#3a2f18"
_WARN_TEXT = "#f6e2b8"
_OK = "#8fce9a"
_BAD = "#f0a098"

_SHAPES = (
    ("Automatic", "auto"),
    ("Tall 2900×4060", "portrait"),
    ("Wide 4060×2900", "landscape"),
)
_SCALES = (("Automatic", "auto"), ("2×", "2"), ("3×", "3"), ("4×", "4"))


def _base_class():
    if not _HAS_DND:
        return ctk.CTk

    class _WithDrop(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.TkdndVersion = TkinterDnD._require(self)

    return _WithDrop


class App(_base_class()):
    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        super().__init__()
        self.title("Displate Upscaler")
        self.configure(fg_color=_BG)
        self.geometry("1140x840")
        self.minsize(1000, 720)
        self._loading = True
        self._busy = False
        self._polling = False
        self._save_job = None
        self._next_id = 0
        self.items: dict[str, QueueItem] = {}
        self.events: queue.Queue = queue.Queue()
        self._cancel_event = threading.Event()
        self._active_engine: NcnnEngine | None = None
        self._selected: str | None = None
        self._preview_key: str | None = None
        self._preview_image = None
        self._photos: list = []
        self._last_output: Path | None = None
        self._settings = load_settings()
        self._header_icon = None
        self._prepare_icons()
        self._build()
        self._apply_settings(self._settings)
        self._loading = False
        self._refresh_plans()
        self._refresh_engine_status()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.report_callback_exception = self._report_exception
        if _HAS_DND and DND_FILES is not None:
            try:
                self.drop_target_register(DND_FILES)
                self.dnd_bind("<<Drop>>", self._on_drop)
                self.drop.drop_target_register(DND_FILES)
                self.drop.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _report_exception(self, exc_type, value, tb) -> None:
        del exc_type, tb
        messagebox.showerror("Displate Upscaler", _friendly(value))

    def _prepare_icons(self) -> None:
        png = asset_path("displate-upscaler.png")
        ico = asset_path("displate-upscaler.ico")
        if png.is_file():
            image = Image.open(png).convert("RGBA")
            self._header_icon = ctk.CTkImage(image, size=(36, 36))
            try:
                photo = ImageTk.PhotoImage(image.resize((32, 32), Image.Resampling.LANCZOS))
                self.iconphoto(True, photo)
                self._icon_photo = photo
            except tk.TclError:
                pass
        if sys.platform == "win32" and ico.is_file():
            try:
                self.iconbitmap(default=str(ico))
            except tk.TclError:
                try:
                    self.iconbitmap(str(ico))
                except tk.TclError:
                    pass

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 4))
        if self._header_icon is not None:
            ctk.CTkLabel(header, text="", image=self._header_icon).pack(side="left", padx=(0, 10))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            titles,
            text="Displate Upscaler",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=_TEXT,
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="Print file at exactly 2900×4060 or 4060×2900, PNG, 300 DPI. Nothing is stretched.",
            text_color=_MUTED,
            anchor="w",
        ).pack(anchor="w")
        self.note = ctk.CTkLabel(
            titles,
            text=(
                "Displate can reject pictures enlarged by software. If you can, generate the art already large, "
                "in a tall 5:7 shape, and use this app to crop it. Your pictures are not uploaded."
            ),
            text_color="#d9c7a2",
            wraplength=980,
            justify="left",
            anchor="w",
        )
        self.note.pack(anchor="w", pady=(4, 0))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=18, pady=8)
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)
        self._build_files(body)
        self._build_settings(body)

        self.banner = ctk.CTkFrame(self, fg_color=_WARN_BG, corner_radius=10)
        self.warning_label = ctk.CTkLabel(
            self.banner,
            text="",
            text_color=_WARN_TEXT,
            wraplength=1040,
            justify="left",
            anchor="w",
        )
        self.warning_label.pack(fill="x", padx=12, pady=8)

        footer = ctk.CTkFrame(self, fg_color=_CARD, corner_radius=12)
        footer.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 8))
        footer.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(footer, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=4, sticky="ew", padx=12, pady=(10, 0))
        top.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(top, text="Add pictures, then make the print files.", text_color=_TEXT, anchor="w")
        self.status.grid(row=0, column=0, sticky="w")
        self.eta = ctk.CTkLabel(top, text="", text_color=_MUTED, anchor="e")
        self.eta.grid(row=0, column=1, sticky="e")
        self.progress = ctk.CTkProgressBar(footer, height=10, progress_color=_GOLD, fg_color="#333a46")
        self.progress.grid(row=1, column=0, columnspan=4, sticky="ew", padx=12, pady=(8, 8))
        self.progress.set(0)
        buttons = ctk.CTkFrame(footer, fg_color="transparent")
        buttons.grid(row=2, column=0, columnspan=4, sticky="ew", padx=12, pady=(0, 12))
        self.start_button = ctk.CTkButton(
            buttons,
            text="Make print files",
            fg_color=_GOLD,
            hover_color=_GOLD_DARK,
            text_color="#1a1408",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._start,
        )
        self.start_button.pack(side="right")
        self.cancel_button = ctk.CTkButton(
            buttons, text="Cancel", fg_color="#3a404c", hover_color="#4a5160", command=self._cancel, state="disabled"
        )
        self.cancel_button.pack(side="right", padx=(0, 8))
        self.open_button = ctk.CTkButton(
            buttons,
            text="Open output folder",
            fg_color="#3a404c",
            hover_color="#4a5160",
            command=self._show_file,
            state="disabled",
        )
        self.open_button.pack(side="right", padx=(0, 8))

        self.log = ctk.CTkTextbox(self, height=56, fg_color=_CARD, text_color=_MUTED)
        self.log.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 14))
        self.log.configure(state="disabled")
        self.bind("<Configure>", self._on_resize, add="+")

    def _build_files(self, body) -> None:
        left = ctk.CTkFrame(body, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.grid_rowconfigure(1, weight=1, minsize=160)
        left.grid_columnconfigure(0, weight=1)
        self.drop = ctk.CTkFrame(left, fg_color=_CARD, corner_radius=12)
        self.drop.grid(row=0, column=0, sticky="ew")
        hint = (
            "Drop pictures or a folder here."
            if _HAS_DND
            else "Add pictures or a folder. A folder adds the pictures inside it."
        )
        ctk.CTkLabel(self.drop, text=hint, text_color=_MUTED).pack(anchor="w", padx=12, pady=(10, 4))
        row = ctk.CTkFrame(self.drop, fg_color="transparent")
        row.pack(anchor="w", padx=12, pady=(0, 10))
        self.add_files_button = ctk.CTkButton(row, text="Add files", width=100, command=self._browse_files)
        self.add_files_button.pack(side="left")
        self.add_folder_button = ctk.CTkButton(
            row, text="Add folder", width=110, fg_color="#3a404c", hover_color="#4a5160", command=self._browse_folder
        )
        self.add_folder_button.pack(side="left", padx=(8, 0))
        self.remove_button = ctk.CTkButton(
            row, text="Remove", width=80, fg_color="#3a404c", hover_color="#4a5160", command=self._remove_selected
        )
        self.remove_button.pack(side="left", padx=(8, 0))
        self.clear_button = ctk.CTkButton(
            row, text="Clear", width=70, fg_color="#3a404c", hover_color="#4a5160", command=self._clear
        )
        self.clear_button.pack(side="left", padx=(8, 0))

        self.list = ctk.CTkScrollableFrame(left, fg_color=_CARD, corner_radius=12, height=180)
        self.list.grid(row=1, column=0, sticky="nsew", pady=(8, 0))

        crop = ctk.CTkFrame(left, fg_color=_CARD, corner_radius=12)
        crop.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        previews = ctk.CTkFrame(crop, fg_color="transparent")
        previews.pack(fill="x", padx=10, pady=(10, 0))
        self.original_label = ctk.CTkLabel(previews, text="Original", text_color=_MUTED)
        self.original_label.pack(side="left", expand=True)
        self.kept_label = ctk.CTkLabel(previews, text="What will be kept", text_color=_MUTED)
        self.kept_label.pack(side="left", expand=True)
        self.detail = ctk.CTkLabel(
            crop,
            text="Add a picture to see the crop.",
            text_color=_TEXT,
            wraplength=560,
            justify="left",
            anchor="w",
        )
        self.detail.pack(anchor="w", padx=12, pady=(6, 0))
        self.h_pos = tk.DoubleVar(value=50)
        self.v_pos = tk.DoubleVar(value=50)
        self.h_caption = ctk.CTkLabel(crop, text="Left / right: Center", text_color=_MUTED, anchor="w")
        self.h_caption.pack(anchor="w", padx=12, pady=(6, 0))
        self.h_scale = ctk.CTkSlider(crop, from_=0, to=100, variable=self.h_pos, command=self._on_crop_slide)
        self.h_scale.pack(fill="x", padx=12)
        self.v_caption = ctk.CTkLabel(crop, text="Top / bottom: Center", text_color=_MUTED, anchor="w")
        self.v_caption.pack(anchor="w", padx=12)
        self.v_scale = ctk.CTkSlider(crop, from_=0, to=100, variable=self.v_pos, command=self._on_crop_slide)
        self.v_scale.pack(fill="x", padx=12, pady=(0, 10))

    def _build_settings(self, body) -> None:
        card = ctk.CTkFrame(body, fg_color=_CARD, corner_radius=12)
        card.grid(row=0, column=1, sticky="nsew")
        ctk.CTkLabel(card, text="Print settings", font=ctk.CTkFont(size=16, weight="bold"), anchor="w").pack(
            anchor="w", padx=14, pady=(12, 6)
        )
        ctk.CTkLabel(card, text="Output", text_color=_MUTED, anchor="w").pack(anchor="w", padx=14)
        self.shape_menu = ctk.CTkSegmentedButton(
            card,
            values=[label for label, _value in _SHAPES],
            command=lambda _value: self._on_options_changed(),
        )
        self.shape_menu.pack(fill="x", padx=14, pady=(2, 8))
        self.shape_menu.set("Automatic")

        ctk.CTkLabel(card, text="Model", text_color=_MUTED, anchor="w").pack(anchor="w", padx=14)
        self.model_var = tk.StringVar()
        self.model_menu = ctk.CTkOptionMenu(
            card,
            variable=self.model_var,
            values=[model.label for model in MODELS],
            command=lambda _value: self._on_options_changed(),
        )
        self.model_menu.pack(fill="x", padx=14, pady=(2, 2))
        self.model_description = ctk.CTkLabel(
            card, text="", text_color=_MUTED, wraplength=340, justify="left", anchor="w"
        )
        self.model_description.pack(anchor="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(card, text="Upscale", text_color=_MUTED, anchor="w").pack(anchor="w", padx=14)
        self.scale_menu = ctk.CTkOptionMenu(
            card,
            values=[label for label, _value in _SCALES],
            command=lambda _value: self._on_options_changed(),
        )
        self.scale_menu.pack(fill="x", padx=14, pady=(2, 2))
        ctk.CTkLabel(
            card,
            text="Automatic picks the step that covers the print. Photo models only do 4×.",
            text_color=_MUTED,
            wraplength=340,
            justify="left",
            anchor="w",
        ).pack(anchor="w", padx=14, pady=(0, 8))

        self.skip_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            card,
            text="Skip AI upscale (crop and resize only)",
            variable=self.skip_var,
            command=self._on_options_changed,
        ).pack(anchor="w", padx=14, pady=(0, 6))
        grain_row = ctk.CTkFrame(card, fg_color="transparent")
        grain_row.pack(fill="x", padx=14)
        self.grain_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(grain_row, text="Light grain", variable=self.grain_var, command=self._on_options_changed).pack(
            side="left"
        )
        self.grain_strength = tk.DoubleVar(value=15)
        self.grain_scale = ctk.CTkSlider(
            grain_row, from_=1, to=100, variable=self.grain_strength, command=self._on_grain, width=120
        )
        self.grain_scale.pack(side="left", padx=(8, 4))
        self.grain_caption = ctk.CTkLabel(grain_row, text="15", text_color=_MUTED, width=28)
        self.grain_caption.pack(side="left")

        ctk.CTkLabel(card, text="Save to", text_color=_MUTED, anchor="w").pack(anchor="w", padx=14, pady=(8, 0))
        self.output_mode = tk.StringVar(value="beside")
        self.save_menu = ctk.CTkSegmentedButton(
            card,
            values=["Next to picture", "Choose folder"],
            command=lambda _value: self._on_options_changed(),
        )
        self.save_menu.pack(fill="x", padx=14, pady=(2, 4))
        folder_row = ctk.CTkFrame(card, fg_color="transparent")
        folder_row.pack(fill="x", padx=14, pady=(0, 8))
        self.output_dir_var = tk.StringVar()
        self.output_entry = ctk.CTkEntry(folder_row, textvariable=self.output_dir_var, placeholder_text="Folder")
        self.output_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(folder_row, text="Browse", width=72, command=self._browse_output).pack(side="left", padx=(6, 0))
        self.output_dir_var.trace_add("write", lambda *_args: self._schedule_save())

        self.more_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(card, text="More settings", variable=self.more_var, command=self._toggle_more).pack(
            anchor="w", padx=14, pady=(0, 6)
        )
        self.more_frame = ctk.CTkFrame(card, fg_color="transparent")
        self._build_more(self.more_frame)

    def _build_more(self, frame) -> None:
        ctk.CTkLabel(frame, text="Memory use", text_color=_MUTED, anchor="w").pack(anchor="w")
        self.tile_menu = ctk.CTkOptionMenu(
            frame,
            values=[label for label, _size in TILE_CHOICES],
            command=lambda _value: self._schedule_save(),
        )
        self.tile_menu.pack(fill="x", pady=(2, 6))
        gpu_row = ctk.CTkFrame(frame, fg_color="transparent")
        gpu_row.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(gpu_row, text="Graphics card", text_color=_MUTED).pack(side="left")
        self.gpu_var = tk.StringVar()
        ctk.CTkEntry(gpu_row, textvariable=self.gpu_var, width=56, placeholder_text="auto").pack(side="left", padx=(8, 0))
        self.gpu_var.trace_add("write", lambda *_args: self._schedule_save())
        ctk.CTkLabel(frame, text="Engine folder", text_color=_MUTED, anchor="w").pack(anchor="w")
        engine_row = ctk.CTkFrame(frame, fg_color="transparent")
        engine_row.pack(fill="x", pady=(2, 6))
        self.engine_var = tk.StringVar()
        ctk.CTkEntry(engine_row, textvariable=self.engine_var).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(engine_row, text="Browse", width=72, command=self._browse_engine).pack(side="left", padx=(6, 0))
        self.engine_var.trace_add("write", lambda *_args: self._schedule_save())
        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.pack(fill="x", pady=(0, 4))
        ctk.CTkButton(actions, text="Download upscaler", command=lambda: self._download(False)).pack(side="left")
        ctk.CTkButton(
            actions, text="Test card", fg_color="#3a404c", hover_color="#4a5160", command=self._test_gpu
        ).pack(side="left", padx=(6, 0))
        self.engine_status = ctk.CTkLabel(frame, text="Upscaler: checking…", text_color=_MUTED, anchor="w")
        self.engine_status.pack(anchor="w", pady=(2, 8))

    def _toggle_more(self) -> None:
        if self.more_var.get():
            self.more_frame.pack(fill="x", padx=14)
            self._refresh_engine_status()
        else:
            self.more_frame.pack_forget()

    def _on_resize(self, event) -> None:
        if event.widget is not self:
            return
        width = max(480, event.width - 48)
        self.note.configure(wraplength=width)
        self.warning_label.configure(wraplength=width - 24)

    def _apply_settings(self, settings: Settings) -> None:
        shape = next(label for label, value in _SHAPES if value == settings.orientation)
        self.shape_menu.set(shape)
        label = next((model.label for model in MODELS if model.id == settings.model), MODELS[0].label)
        self.model_var.set(label)
        scale = next(text for text, value in _SCALES if value == settings.scale_choice)
        self.scale_menu.set(scale)
        self.skip_var.set(settings.skip_ai)
        self.grain_var.set(settings.grain)
        self.grain_strength.set(settings.grain_strength or 15)
        self.h_pos.set(settings.h_pos)
        self.v_pos.set(settings.v_pos)
        tile_label = next((text for text, size in TILE_CHOICES if size == settings.tile_size), TILE_CHOICES[0][0])
        self.tile_menu.set(tile_label)
        self.gpu_var.set(settings.gpu)
        self.engine_var.set(settings.engine_dir.strip() or str(default_engine_dir()))
        self.output_dir_var.set(settings.output_dir)
        self.output_mode.set(settings.output_mode)
        self.save_menu.set("Choose folder" if settings.output_mode == "folder" else "Next to picture")
        self._sync_dependent_widgets()
        self._update_crop_captions()

    def _on_options_changed(self) -> None:
        if self._loading:
            return
        if self.save_menu.get() == "Choose folder":
            self.output_mode.set("folder")
        else:
            self.output_mode.set("beside")
        self._sync_dependent_widgets()
        self._refresh_plans()
        self._draw_preview()
        self._schedule_save()

    def _on_crop_slide(self, _value=None) -> None:
        if self._loading:
            return
        self._update_crop_captions()
        self._refresh_plans()
        self._draw_preview()
        self._schedule_save()

    def _on_grain(self, _value=None) -> None:
        if self._loading:
            return
        self.grain_caption.configure(text=str(int(round(float(self.grain_strength.get())))))
        self._schedule_save()

    def _sync_dependent_widgets(self) -> None:
        model = self._selected_model()
        if self.skip_var.get():
            self.model_menu.configure(state="disabled")
            self.scale_menu.configure(state="disabled")
            self.model_description.configure(text="Not used while AI upscale is off.")
        else:
            self.model_menu.configure(state="normal")
            self.scale_menu.configure(state="normal")
            self.model_description.configure(text=model.description)
            if model.kind == "x4":
                self.scale_menu.configure(values=["Automatic", "4×"])
                if self.scale_menu.get() not in {"Automatic", "4×"}:
                    self.scale_menu.set("Automatic")
            else:
                self.scale_menu.configure(values=[label for label, _value in _SCALES])
        if self.grain_var.get():
            self.grain_scale.configure(state="normal")
        else:
            self.grain_scale.configure(state="disabled")
        self.grain_caption.configure(text=str(int(round(float(self.grain_strength.get())))))

    def _update_crop_captions(self) -> None:
        self.h_caption.configure(text=f"Left / right: {_pos_caption(self.h_pos.get(), True)}")
        self.v_caption.configure(text=f"Top / bottom: {_pos_caption(self.v_pos.get(), False)}")

    def _schedule_save(self) -> None:
        if self._loading:
            return
        if self._save_job is not None:
            self.after_cancel(self._save_job)
        self._save_job = self.after(400, self._save_settings_from_widgets)

    def _save_settings_from_widgets(self) -> None:
        self._save_job = None
        if self._loading:
            return
        try:
            save_settings(self._settings_from_widgets())
        except OSError as exc:
            self._log(f"Could not save settings. {exc}", "warn")

    def _settings_from_widgets(self) -> Settings:
        engine_text = self.engine_var.get().strip()
        engine_path = Path(engine_text).expanduser() if engine_text else default_engine_dir()
        try:
            same = engine_path.resolve() == default_engine_dir().resolve()
        except OSError:
            same = str(engine_path) == str(default_engine_dir())
        return Settings(
            engine_dir="" if same else engine_text,
            output_mode="folder" if self.save_menu.get() == "Choose folder" else "beside",
            output_dir=self.output_dir_var.get().strip(),
            model=self._selected_model().id,
            orientation=self._shape_value(),
            h_pos=float(self.h_pos.get()),
            v_pos=float(self.v_pos.get()),
            skip_ai=bool(self.skip_var.get()),
            grain=bool(self.grain_var.get()),
            grain_strength=float(self.grain_strength.get()),
            tile_size=self._selected_tile(),
            gpu=self.gpu_var.get().strip(),
            last_open_dir=self._settings.last_open_dir,
            scale_choice=self._scale_value(),
        )

    def _job_options(self) -> JobOptions:
        return JobOptions(
            model=self._selected_model().id,
            orientation=self._shape_value(),
            h_pos=float(self.h_pos.get()),
            v_pos=float(self.v_pos.get()),
            skip_ai=bool(self.skip_var.get()),
            grain_enabled=bool(self.grain_var.get()),
            grain_strength=float(self.grain_strength.get()),
            tile_size=self._selected_tile(),
            gpu_id=parse_gpu(self.gpu_var.get()),
            scale_choice=self._scale_value(),
        )

    def _shape_value(self) -> str:
        label = self.shape_menu.get()
        return next(value for text, value in _SHAPES if text == label)

    def _scale_value(self) -> str:
        label = self.scale_menu.get()
        return next((value for text, value in _SCALES if text == label), "auto")

    def _selected_model(self):
        label = self.model_var.get()
        for model in MODELS:
            if model.label == label:
                return model
        return MODELS[0]

    def _selected_tile(self) -> int:
        label = self.tile_menu.get()
        for text, size in TILE_CHOICES:
            if text == label:
                return size
        return 256

    def _engine_dir(self) -> Path:
        text = self.engine_var.get().strip()
        return Path(text).expanduser() if text else default_engine_dir()

    def _output_dir(self) -> Path | None:
        if self.save_menu.get() != "Choose folder":
            return None
        text = self.output_dir_var.get().strip()
        if not text:
            raise UpscaleError("Choose a folder to save into, or save next to each picture.")
        return Path(text).expanduser()

    def _initial_dir(self) -> str:
        text = self._settings.last_open_dir.strip()
        if text and Path(text).is_dir():
            return text
        return str(Path.home())

    def _remember_dir(self, path: Path) -> None:
        folder = path if path.is_dir() else path.parent
        if folder.is_dir():
            self._settings.last_open_dir = str(folder)
            self._schedule_save()

    def _browse_files(self) -> None:
        chosen = filedialog.askopenfilenames(
            title="Add pictures",
            initialdir=self._initial_dir(),
            filetypes=[
                ("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff"),
                ("All files", "*.*"),
            ],
        )
        if chosen:
            self._remember_dir(Path(chosen[0]).parent)
            self.add_paths([Path(item) for item in chosen])

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(title="Add a folder of pictures", initialdir=self._initial_dir())
        if chosen:
            self._remember_dir(Path(chosen))
            self.add_paths([Path(chosen)])

    def _browse_output(self) -> None:
        initial = self.output_dir_var.get().strip() or self._initial_dir()
        chosen = filedialog.askdirectory(title="Folder for the print files", initialdir=initial)
        if chosen:
            self.output_dir_var.set(chosen)
            self.save_menu.set("Choose folder")
            self._on_options_changed()

    def _browse_engine(self) -> None:
        chosen = filedialog.askdirectory(title="Engine folder", initialdir=str(self._engine_dir()))
        if chosen:
            self.engine_var.set(chosen)
            self._refresh_engine_status()
            self._schedule_save()

    def _on_drop(self, event) -> None:
        try:
            raw = self.tk.splitlist(event.data)
        except Exception:
            raw = str(event.data).split()
        paths = [Path(str(item)) for item in raw if str(item).strip()]
        if paths:
            self._remember_dir(paths[0])
            self.add_paths(paths)

    def add_paths(self, paths: list[Path]) -> None:
        added = 0
        known = {str(item.path) for item in self.items.values()}
        for path in collect_images(paths):
            try:
                resolved = path.resolve()
            except OSError:
                resolved = path
            if str(resolved) in known:
                continue
            try:
                width, height = read_display_size(resolved)
                error = None
            except UpscaleError as exc:
                width, height = 0, 0
                error = str(exc)
            item = QueueItem(resolved, width, height, error)
            item.thumb = _thumbnail(resolved)
            iid = f"f{self._next_id}"
            self._next_id += 1
            self.items[iid] = item
            known.add(str(resolved))
            self._add_row(iid, item)
            added += 1
        if added == 0:
            self._log("No new pictures found. Use PNG, JPG, WEBP, BMP, or TIFF.", "warn")
            return
        if self._selected is None and self.items:
            self._select(next(iter(self.items)))
        self._refresh_plans()
        self._update_ready_status()

    def _add_row(self, iid: str, item: QueueItem) -> None:
        row = ctk.CTkFrame(self.list, fg_color=_CARD_2, corner_radius=8)
        row.pack(fill="x", pady=3, padx=2)
        if item.thumb is not None:
            ctk.CTkLabel(row, text="", image=item.thumb, width=56).pack(side="left", padx=6, pady=6)
        text = ctk.CTkFrame(row, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True, pady=6)
        name = ctk.CTkLabel(text, text=item.path.name, anchor="w", text_color=_TEXT)
        name.pack(anchor="w")
        status = ctk.CTkLabel(text, text=_size_text(item), anchor="w", text_color=_MUTED)
        status.pack(anchor="w")
        item.row = row
        item.status_label = status

        def select(_event=None, iid=iid):
            self._select(iid)

        for widget in (row, text, name, status):
            widget.bind("<Button-1>", select)

    def _select(self, iid: str) -> None:
        self._selected = iid
        for key, item in self.items.items():
            if item.row is not None:
                item.row.configure(fg_color="#3a3324" if key == iid else _CARD_2)
        item = self.items.get(iid)
        if item is None or item.error:
            self._preview_image = None
            self._draw_preview()
            return
        if iid != self._preview_key:
            try:
                image = prepare_image(item.path)
            except UpscaleError as exc:
                item.error = str(exc)
                self._set_row_status(str(item.path), str(exc))
                return
            if image.size != (item.width, item.height):
                item.width, item.height = image.size
            self._preview_image = image
            self._preview_key = iid
        self._draw_preview()

    def _remove_selected(self) -> None:
        if self._busy or self._selected is None:
            return
        item = self.items.pop(self._selected, None)
        if item and item.row is not None:
            item.row.destroy()
        self._selected = None
        self._preview_key = None
        self._preview_image = None
        if self.items:
            self._select(next(iter(self.items)))
        else:
            self._draw_preview()
            self._show_warning("")
        self._refresh_plans()
        self._update_ready_status()

    def _clear(self) -> None:
        if self._busy:
            return
        for item in self.items.values():
            if item.row is not None:
                item.row.destroy()
        self.items.clear()
        self._selected = None
        self._preview_key = None
        self._preview_image = None
        self._draw_preview()
        self._show_warning("")
        self._update_ready_status()

    def _ordered_items(self) -> list[QueueItem]:
        return list(self.items.values())

    def _refresh_plans(self) -> None:
        if self._loading:
            return
        try:
            options = self._job_options()
        except UpscaleError as exc:
            self._show_warning(str(exc))
            return
        selected_warnings: list[str] = []
        other_warnings = 0
        for iid, item in self.items.items():
            if item.error or item.width < 2 or item.height < 2:
                self._set_row_status(str(item.path), item.error or "Too small")
                continue
            try:
                plan = plan_job(item.width, item.height, options)
            except UpscaleError as exc:
                self._set_row_status(str(item.path), str(exc))
                continue
            if not self._busy:
                self._set_row_status(str(item.path), plan.short_label())
            if plan.warnings:
                if iid == self._selected:
                    selected_warnings.extend(plan.warnings)
                else:
                    other_warnings += 1
            if iid == self._selected:
                self.detail.configure(text=plan.summary())
        text = "\n\n".join(selected_warnings)
        if other_warnings == 1:
            extra = "1 other picture in the list also needs attention."
        elif other_warnings:
            extra = f"{other_warnings} other pictures in the list also need attention."
        else:
            extra = ""
        if extra and text:
            text += "\n\n" + extra
        elif extra:
            text = extra + " Select one to read it."
        self._show_warning(text)

    def _draw_preview(self) -> None:
        image = self._preview_image
        item = self.items.get(self._selected) if self._selected else None
        if image is None or item is None or item.error:
            self.original_label.configure(image=None, text="Original")
            self.kept_label.configure(image=None, text="What will be kept")
            return
        try:
            plan = plan_job(image.size[0], image.size[1], self._job_options())
        except UpscaleError as exc:
            self.detail.configure(text=str(exc))
            return
        original = _fit_with_box(image, plan.crop_box, 220, 120)
        kept = _fit_plain(image.crop(plan.crop_box), 220, 120)
        original_photo = ctk.CTkImage(original, size=original.size)
        kept_photo = ctk.CTkImage(kept, size=kept.size)
        self._photos = [original_photo, kept_photo]
        self.original_label.configure(image=original_photo, text="")
        self.kept_label.configure(image=kept_photo, text="")
        self.detail.configure(text=plan.summary())

    def _show_warning(self, text: str) -> None:
        if not text:
            self.banner.grid_remove()
            self.warning_label.configure(text="")
            return
        self.warning_label.configure(text=text)
        self.banner.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 6))

    def _start(self) -> None:
        if self._busy:
            return
        items = self._ordered_items()
        if not items:
            messagebox.showinfo("Displate Upscaler", "Add at least one picture.")
            return
        try:
            options = self._job_options()
            output_dir = self._output_dir()
        except UpscaleError as exc:
            messagebox.showerror("Displate Upscaler", str(exc))
            return
        self._save_settings_from_widgets()
        engine = NcnnEngine(self._engine_dir())
        if self._needs_ai(items, options) and not engine.ready():
            answer = messagebox.askyesno(
                "Download the upscaler",
                "The graphics-card upscaler is not installed yet.\n\n"
                "Displate Upscaler can download it now (about 45 MB). "
                "It is free software called Real-ESRGAN. It will be saved in:\n\n"
                f"{engine.engine_dir}\n\n"
                "Download it now?",
            )
            if not answer:
                return
            self._download(then_start=True)
            return
        self._run_batch(items, options, output_dir, engine)

    def _needs_ai(self, items: list[QueueItem], options: JobOptions) -> bool:
        for item in items:
            if item.error or item.width < 2:
                continue
            try:
                if plan_job(item.width, item.height, options).ai_scale:
                    return True
            except UpscaleError:
                continue
        return False

    def _run_batch(self, items, options, output_dir, engine: NcnnEngine) -> None:
        self._active_engine = engine
        self._cancel_event = threading.Event()
        paths = [item.path for item in items]
        self._set_busy(True)
        self._set_progress(0, f"Starting {len(paths)} picture(s)…", "Estimating time…")
        self._log(f"Starting {len(paths)} picture(s).", "info")

        def worker() -> None:
            try:
                results = process_batch(
                    paths,
                    options,
                    engine,
                    output_dir=output_dir,
                    on_event=self.events.put,
                    cancel=self._cancel_event,
                )
            except Exception as exc:
                self.events.put({"kind": "log", "level": "error", "text": _friendly(exc)})
                results = []
            ok = sum(1 for item in results if item.output)
            bad = sum(1 for item in results if item.error and not item.cancelled)
            stopped = any(item.cancelled for item in results)
            warned = any(item.plan and item.plan.warnings for item in results)
            last = next((item.output for item in reversed(results) if item.output), None)
            self.events.put(
                {"kind": "done", "ok": ok, "bad": bad, "stopped": stopped, "warned": warned, "last": last}
            )

        self._ensure_poll()
        threading.Thread(target=worker, daemon=True).start()

    def _download(self, then_start: bool) -> None:
        if self._busy:
            return
        engine = NcnnEngine(self._engine_dir())
        self._active_engine = engine
        self._cancel_event = threading.Event()
        self._set_busy(True)
        self._log(f"Downloading the upscaler into {engine.engine_dir}", "info")

        def worker() -> None:
            failed = False
            try:
                engine.download(
                    on_progress=lambda fraction, message: self.events.put(
                        {"kind": "progress", "fraction": fraction, "status": message, "eta": ""}
                    ),
                    cancel=self._cancel_event,
                )
            except Cancelled:
                failed = True
                self.events.put({"kind": "log", "level": "warn", "text": "Download stopped."})
            except Exception as exc:
                failed = True
                self.events.put({"kind": "log", "level": "error", "text": _friendly(exc)})
                self.events.put({"kind": "dialog", "title": "Download failed", "text": _friendly(exc), "error": True})
            if failed or not then_start:
                if not failed:
                    self.events.put({"kind": "log", "level": "ok", "text": "Upscaler installed."})
                    self.events.put({"kind": "dialog", "title": "Upscaler", "text": "The upscaler is installed and ready."})
                self.events.put({"kind": "done", "silent": True})
            else:
                self.events.put({"kind": "log", "level": "ok", "text": "Upscaler installed."})
                self.events.put({"kind": "downloaded"})

        self._ensure_poll()
        threading.Thread(target=worker, daemon=True).start()

    def _test_gpu(self) -> None:
        if self._busy:
            return
        engine = NcnnEngine(self._engine_dir())
        if not engine.ready():
            messagebox.showinfo("Displate Upscaler", "The upscaler is not in the engine folder yet. Download it first.")
            return
        self._active_engine = engine
        self._cancel_event = threading.Event()
        self._set_busy(True)
        self._set_progress(None, "Testing the graphics card…", "The first test can take a minute.")

        def worker() -> None:
            try:
                message = engine.self_test(
                    on_log=lambda text, level: self.events.put({"kind": "log", "level": level, "text": text})
                )
                self.events.put({"kind": "log", "level": "ok", "text": message})
                self.events.put({"kind": "dialog", "title": "Graphics card", "text": message})
            except Cancelled:
                self.events.put({"kind": "log", "level": "warn", "text": "Stopped."})
            except Exception as exc:
                self.events.put({"kind": "log", "level": "error", "text": _friendly(exc)})
                self.events.put({"kind": "dialog", "title": "Graphics card", "text": _friendly(exc), "error": True})
            finally:
                self.events.put({"kind": "done", "silent": True})

        self._ensure_poll()
        threading.Thread(target=worker, daemon=True).start()

    def _cancel(self) -> None:
        self._cancel_event.set()
        if self._active_engine is not None:
            self._active_engine.kill()
        self._log("Stopping…", "warn")
        self.status.configure(text="Stopping…")

    def _ensure_poll(self) -> None:
        if self._polling:
            return
        self._polling = True
        self.after(100, self._poll)

    def _poll(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            self._handle(event)
        if self._busy:
            self.after(100, self._poll)
        else:
            self._polling = False

    def _handle(self, event: dict) -> None:
        kind = event.get("kind")
        if kind == "log":
            self._log(str(event.get("text", "")), str(event.get("level", "info")))
        elif kind == "progress":
            self._set_progress(event.get("fraction"), str(event.get("status", "")), str(event.get("eta", "")))
            path = event.get("path")
            file_fraction = event.get("file_fraction")
            if path and file_fraction is not None:
                self._set_row_status(str(path), f"Upscaling {int(float(file_fraction) * 100)}%")
        elif kind == "file_status":
            self._set_row_status(str(event.get("path", "")), str(event.get("status", "")))
        elif kind == "file_done":
            output = event.get("output")
            if isinstance(output, Path):
                self._last_output = output
                self.open_button.configure(state="normal")
        elif kind == "dialog":
            text = str(event.get("text", ""))
            if event.get("error"):
                messagebox.showerror(str(event.get("title", "Displate Upscaler")), text)
            else:
                messagebox.showinfo(str(event.get("title", "Displate Upscaler")), text)
            self._refresh_engine_status()
        elif kind == "downloaded":
            self._set_busy(False)
            self._refresh_engine_status()
            self._start()
        elif kind == "done":
            last = event.get("last")
            if isinstance(last, Path):
                self._last_output = last
                self.open_button.configure(state="normal")
            self._set_progress(0 if event.get("silent") else 1, "Ready.", "")
            self._set_busy(False)
            self._refresh_engine_status()
            if not event.get("silent"):
                self._finish_dialog(event)

    def _finish_dialog(self, event: dict) -> None:
        ok = int(event.get("ok", 0))
        bad = int(event.get("bad", 0))
        if event.get("stopped"):
            text = f"Stopped.\n\n{ok} print file(s) were saved before that."
        else:
            text = f"Finished.\n\n{ok} print file(s) saved."
        if bad:
            text += f"\n{bad} could not be saved. The reason is in the notes."
        text += "\n\nYour original pictures were not changed."
        if event.get("warned"):
            text += "\n\nAt least one picture needed a heavy enlargement. Displate may still reject those."
        messagebox.showinfo("Displate Upscaler", text)

    def _set_row_status(self, path: str, status: str) -> None:
        for item in self.items.values():
            if str(item.path) == path and item.status_label is not None:
                item.status_label.configure(text=status)
                return

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for button in (self.start_button, self.add_files_button, self.add_folder_button, self.remove_button, self.clear_button):
            button.configure(state=state)
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def _set_progress(self, fraction, status: str, eta: str) -> None:
        if status:
            count = ""
            self.status.configure(text=status if not count else status)
        if eta:
            self.eta.configure(text=eta)
        elif fraction == 1:
            self.eta.configure(text="")
        if fraction is None:
            self.progress.configure(mode="indeterminate")
            self.progress.start()
            return
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.set(max(0.0, min(1.0, float(fraction))))

    def _log(self, text: str, level: str = "info") -> None:
        if not text:
            return
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _update_ready_status(self) -> None:
        if self._busy:
            return
        count = len(self.items)
        if count == 0:
            self.status.configure(text="Add pictures, then make the print files.")
        else:
            noun = "picture" if count == 1 else "pictures"
            self.status.configure(text=f"{count} {noun} ready.")

    def _refresh_engine_status(self) -> None:
        try:
            ready = NcnnEngine(self._engine_dir()).ready()
        except UpscaleError:
            ready = False
        color = _OK if ready else _MUTED
        self.engine_status.configure(
            text="Upscaler: ready in the engine folder" if ready else "Upscaler: not downloaded yet",
            text_color=color,
        )

    def _show_file(self) -> None:
        if self._last_output is not None:
            reveal_file(self._last_output)
        elif self.save_menu.get() == "Choose folder" and self.output_dir_var.get().strip():
            open_folder(Path(self.output_dir_var.get().strip()))

    def _on_close(self) -> None:
        if self._busy:
            if not messagebox.askokcancel("Displate Upscaler", "A picture is still processing. Stop and close?"):
                return
            self._cancel()
        self._loading = False
        self._save_settings_from_widgets()
        self.destroy()


@dataclass
class QueueItem:
    path: Path
    width: int
    height: int
    error: str | None = None
    thumb: ctk.CTkImage | None = None
    row: ctk.CTkFrame | None = None
    status_label: ctk.CTkLabel | None = field(default=None)


def run_app() -> None:
    app = App()
    app.mainloop()


def _thumbnail(path: Path) -> ctk.CTkImage | None:
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((72, 72))
            thumb = image.convert("RGB")
        return ctk.CTkImage(thumb, size=thumb.size)
    except Exception:
        return None


def _fit_plain(image: Image.Image, max_w: int, max_h: int) -> Image.Image:
    fitted, _scale = _fit(image, max_w, max_h)
    return fitted


def _fit_with_box(image: Image.Image, box, max_w: int, max_h: int) -> Image.Image:
    fitted, scale = _fit(image, max_w, max_h)
    if box is None:
        return fitted
    draw = ImageDraw.Draw(fitted)
    left, top, right, bottom = box
    draw.rectangle(
        (left * scale, top * scale, right * scale, bottom * scale),
        outline=(224, 160, 69),
        width=max(2, fitted.width // 80),
    )
    return fitted


def _fit(image: Image.Image, max_w: int, max_h: int):
    width, height = image.size
    scale = min(max_w / width, max_h / height)
    size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
    return image.resize(size, Image.Resampling.LANCZOS).convert("RGB"), scale


def _pos_caption(value: float, horizontal: bool) -> str:
    number = float(value)
    if abs(number - 50) <= 0.6:
        return "Center"
    if horizontal:
        return "Toward the left" if number < 50 else "Toward the right"
    return "Toward the top" if number < 50 else "Toward the bottom"


def _size_text(item: QueueItem) -> str:
    if item.width < 1 or item.height < 1:
        return "Could not read this picture"
    return f"{item.width} × {item.height}"


def _friendly(exc: BaseException) -> str:
    text = str(exc).strip() or "Something went wrong."
    if len(text) > 700:
        text = text[:700] + "…"
    return text


def open_folder(path: Path) -> None:
    target = str(path)
    if sys.platform == "win32":
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", target], check=False)
    else:
        subprocess.run(["xdg-open", target], check=False)


def reveal_file(path: Path) -> None:
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(path)], **windows_subprocess_kwargs())
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)], check=False)
    else:
        open_folder(path.parent)
