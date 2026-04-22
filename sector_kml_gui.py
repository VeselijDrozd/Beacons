import math
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
import xml.etree.ElementTree as ET
from xml.dom import minidom
import hashlib
import os
import shutil
import urllib.request
import base64


KML_NS = {"kml": "http://www.opengis.net/kml/2.2"}
APP_SOURCE_TAG = "sector_kml_gui"
DEFAULT_FILL_COLOR_KML = "3F0000FF"
KML_URI = "http://www.opengis.net/kml/2.2"
TILE_SIZE = 256
MAP_SOURCES = {
    "OSM": {
        "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors",
    },
    "Esri Satellite": {
        "url": "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attribution": "Source: Esri, Maxar, Earthstar Geographics",
    },
}


class SectorKMLApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("KML Sector Generator")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        self.root.geometry(f"{screen_w}x{int(screen_h * 0.9)}+0+0")
        self.root.minsize(980, 620)

        self.points = []
        self.azimuths = {}
        self.current_file_path = ""
        self.tile_cache = {}
        self._preview_tile_refs = []
        self.max_context_points = 7
        self.active_point_index = None
        self.preview_pan_x = 0.0
        self.preview_pan_y = 0.0
        self._preview_drag_last_x = None
        self._preview_drag_last_y = None
        self._preview_is_dragging = False
        self.tile_cache_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tile_cache")
        os.makedirs(self.tile_cache_dir, exist_ok=True)

        self.input_file_var = tk.StringVar(value="")
        self.forward_var = tk.IntVar(value=30)
        self.backward_var = tk.IntVar(value=5)
        self.side_var = tk.IntVar(value=20)
        self.fill_color_var = tk.StringVar(value=DEFAULT_FILL_COLOR_KML)
        self.map_source_var = tk.StringVar(value="OSM")
        self.preview_zoom_auto_var = tk.BooleanVar(value=True)
        self.preview_zoom_var = tk.IntVar(value=17)

        self.selected_name_var = tk.StringVar(value="Точка не выбрана")
        self.selected_azimuth_var = tk.IntVar(value=0)

        self._build_ui()
        self.forward_var.trace_add("write", self.on_shape_change)
        self.backward_var.trace_add("write", self.on_shape_change)
        self.side_var.trace_add("write", self.on_shape_change)

    def _build_ui(self) -> None:
        top_frame = ttk.Frame(self.root, padding=10)
        top_frame.pack(fill="x")

        ttk.Label(top_frame, text="Входной KML:").pack(side="left")
        ttk.Entry(top_frame, textvariable=self.input_file_var, width=70).pack(side="left", padx=6)
        ttk.Button(top_frame, text="Открыть...", command=self.choose_input_file).pack(side="left")

        center_frame = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        center_frame.pack(fill="both", expand=True)
        center_frame.columnconfigure(0, weight=3)
        center_frame.columnconfigure(1, weight=2)
        center_frame.rowconfigure(0, weight=1)
        center_frame.rowconfigure(1, weight=2)

        list_frame = ttk.LabelFrame(center_frame, text="Список точек", padding=8)
        list_frame.grid(row=0, column=0, rowspan=2, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=3)
        list_frame.rowconfigure(1, weight=0)
        list_frame.rowconfigure(2, weight=2)

        points_list_container = ttk.Frame(list_frame)
        points_list_container.grid(row=0, column=0, sticky="nsew")
        points_list_container.columnconfigure(0, weight=1)
        points_list_container.rowconfigure(0, weight=1)

        self.point_listbox = tk.Listbox(points_list_container, exportselection=False, selectmode=tk.EXTENDED)
        self.point_listbox.grid(row=0, column=0, sticky="nsew")
        self.point_listbox.bind("<<ListboxSelect>>", self.on_point_select)
        ttk.Label(
            list_frame,
            text="Выделяйте до 7 точек (Ctrl/Shift).\nАктивная точка редактируется ползунком.",
            foreground="#666666",
        ).grid(row=1, column=0, sticky="w", pady=(6, 6))

        list_scroll = ttk.Scrollbar(points_list_container, orient="vertical", command=self.point_listbox.yview)
        list_scroll.grid(row=0, column=1, sticky="ns")
        self.point_listbox.configure(yscrollcommand=list_scroll.set)

        context_frame = ttk.LabelFrame(list_frame, text="Контекст (до 7)", padding=6)
        context_frame.grid(row=2, column=0, sticky="nsew")
        context_frame.columnconfigure(0, weight=1)
        context_frame.rowconfigure(0, weight=1)

        self.context_listbox = tk.Listbox(context_frame, exportselection=False, height=7)
        self.context_listbox.grid(row=0, column=0, sticky="nsew")
        self.context_listbox.bind("<<ListboxSelect>>", self.make_context_point_active)
        self.context_listbox.bind("<Double-Button-1>", self.make_context_point_active)
        self.context_listbox.bind("<Return>", self.make_context_point_active)

        context_scroll = ttk.Scrollbar(context_frame, orient="vertical", command=self.context_listbox.yview)
        context_scroll.grid(row=0, column=1, sticky="ns")
        self.context_listbox.configure(yscrollcommand=context_scroll.set)


        control_frame = ttk.LabelFrame(center_frame, text="Параметры", padding=12)
        control_frame.grid(row=0, column=1, sticky="new", padx=(10, 0))

        ttk.Label(control_frame, text="Выбрана:").pack(anchor="w")
        ttk.Label(control_frame, textvariable=self.selected_name_var).pack(anchor="w", pady=(0, 10))

        ttk.Label(control_frame, text="Азимут выбранной точки (0-359):").pack(anchor="w")
        self.azimuth_scale = ttk.Scale(
            control_frame,
            from_=0,
            to=359,
            orient="horizontal",
            command=self.on_slider_move
        )
        self.azimuth_scale.pack(fill="x", pady=(4, 2))

        azimuth_entry = ttk.Spinbox(
            control_frame,
            from_=0,
            to=359,
            textvariable=self.selected_azimuth_var,
            width=8,
            command=self.on_spinbox_change,
            wrap=True
        )
        azimuth_entry.pack(anchor="w")
        azimuth_entry.bind("<Return>", self.on_spinbox_change_event)
        azimuth_entry.bind("<FocusOut>", self.on_spinbox_change_event)

        ttk.Separator(control_frame, orient="horizontal").pack(fill="x", pady=10)

        ttk.Label(control_frame, text="Вперед по азимуту (м):").pack(anchor="w")
        ttk.Spinbox(control_frame, from_=1, to=10000, textvariable=self.forward_var, width=10).pack(anchor="w", pady=(2, 8))

        ttk.Label(control_frame, text="Назад (м):").pack(anchor="w")
        ttk.Spinbox(control_frame, from_=1, to=10000, textvariable=self.backward_var, width=10).pack(anchor="w", pady=(2, 8))

        ttk.Label(control_frame, text="Влево/вправо (м):").pack(anchor="w")
        ttk.Spinbox(control_frame, from_=1, to=10000, textvariable=self.side_var, width=10).pack(anchor="w", pady=(2, 10))

        color_row = ttk.Frame(control_frame)
        color_row.pack(fill="x", pady=(0, 10))
        ttk.Button(color_row, text="Выбрать цвет", command=self.choose_color).pack(side="left")
        self.color_preview = tk.Canvas(color_row, width=36, height=18, highlightthickness=1, highlightbackground="#999999")
        self.color_preview.pack(side="left", padx=(8, 0))
        self._update_color_preview()

        map_row = ttk.Frame(control_frame)
        map_row.pack(fill="x", pady=(0, 8))
        ttk.Label(map_row, text="Подложка:").pack(side="left")
        self.map_source_combo = ttk.Combobox(
            map_row,
            textvariable=self.map_source_var,
            state="readonly",
            width=16,
            values=list(MAP_SOURCES.keys()),
        )
        self.map_source_combo.pack(side="left", padx=(6, 0))
        self.map_source_combo.bind("<<ComboboxSelected>>", self.on_preview_settings_change)

        zoom_row = ttk.Frame(control_frame)
        zoom_row.pack(fill="x", pady=(0, 10))
        ttk.Checkbutton(
            zoom_row,
            text="Авто-зум",
            variable=self.preview_zoom_auto_var,
            command=self.on_preview_settings_change,
        ).pack(side="left")
        ttk.Button(zoom_row, text="-", width=3, command=lambda: self.adjust_preview_zoom(-1)).pack(side="left", padx=(8, 2))
        ttk.Button(zoom_row, text="+", width=3, command=lambda: self.adjust_preview_zoom(1)).pack(side="left")
        self.preview_zoom_spin = ttk.Spinbox(
            zoom_row,
            from_=2,
            to=19,
            width=4,
            textvariable=self.preview_zoom_var,
            command=self.on_preview_settings_change,
        )
        self.preview_zoom_spin.pack(side="left", padx=(6, 0))
        self.preview_zoom_spin.bind("<Return>", self.on_preview_settings_change)
        self.preview_zoom_spin.bind("<FocusOut>", self.on_preview_settings_change)

        ttk.Button(control_frame, text="Применить азимут ко всем", command=self.apply_current_azimuth_to_all).pack(fill="x")
        ttk.Button(control_frame, text="Сохранить", command=self.save_kml).pack(fill="x", pady=(8, 0))
        ttk.Button(control_frame, text="Экспорт KML как...", command=self.export_kml).pack(fill="x", pady=(8, 0))

        preview_frame = ttk.LabelFrame(center_frame, text="Превью сектора", padding=8)
        preview_frame.grid(row=1, column=1, sticky="nsew", padx=(10, 0), pady=(10, 0))

        self.preview_canvas = tk.Canvas(preview_frame, width=420, height=360, bg="white", highlightthickness=1, highlightbackground="#d9d9d9")
        self.preview_canvas.pack(fill="both", expand=True)
        self.preview_canvas.bind("<MouseWheel>", self.on_preview_mousewheel)
        self.preview_canvas.bind("<ButtonPress-1>", self.on_preview_drag_start)
        self.preview_canvas.bind("<B1-Motion>", self.on_preview_drag_move)
        self.preview_canvas.bind("<ButtonRelease-1>", self.on_preview_drag_end)
        self.preview_canvas.bind("<Double-Button-1>", self.reset_preview_pan)
        self._draw_preview()

        status_frame = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        status_frame.pack(fill="x")
        self.status_var = tk.StringVar(value="Откройте KML файл, точки загрузятся автоматически.")
        ttk.Label(status_frame, textvariable=self.status_var).pack(anchor="w")

    def choose_input_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Выберите входной KML файл",
            filetypes=[("KML files", "*.kml"), ("All files", "*.*")]
        )
        if path:
            self.input_file_var.set(path)
            self.current_file_path = path
            self.load_points()

    def load_points(self) -> None:
        path = self.input_file_var.get().strip()
        if not path:
            messagebox.showwarning("Нет файла", "Выберите входной KML файл.")
            return
        self.current_file_path = path

        try:
            points, loaded_azimuths, loaded_forward, loaded_backward, loaded_side, loaded_color = parse_kml_state(path)
        except Exception as exc:
            messagebox.showerror("Ошибка чтения KML", str(exc))
            return

        self.points = points
        self.azimuths = {}
        self.point_listbox.delete(0, tk.END)

        for idx, point in enumerate(self.points):
            name = point["name"]
            point_id = point["id"]
            self.azimuths[point_id] = int(loaded_azimuths.get(point_id, (idx * 15) % 360)) % 360
            self.point_listbox.insert(tk.END, name)

        if loaded_forward is not None and loaded_forward > 0:
            self.forward_var.set(int(loaded_forward))
        if loaded_backward is not None and loaded_backward > 0:
            self.backward_var.set(int(loaded_backward))
        if loaded_side is not None and loaded_side > 0:
            self.side_var.set(int(loaded_side))
        if loaded_color is not None and _is_valid_kml_color(loaded_color):
            self.fill_color_var.set(loaded_color.upper())
        self._update_color_preview()

        if self.points:
            self.point_listbox.selection_clear(0, tk.END)
            self.point_listbox.selection_set(0)
            self.point_listbox.activate(0)
            self.point_listbox.event_generate("<<ListboxSelect>>")
            self.status_var.set(f"Загружено точек: {len(self.points)}")
        else:
            self.selected_name_var.set("Точка не выбрана")
            self.selected_azimuth_var.set(0)
            self.azimuth_scale.set(0)
            self.status_var.set("В файле не найдено точек (Placemark -> Point).")
            self._refresh_context_block([])
        self._draw_preview()

    def on_point_select(self, _event=None) -> None:
        selection = self._normalize_context_selection()
        self._refresh_context_block(selection)
        active_index = selection[0] if selection else None
        if active_index is None:
            return
        self._set_active_point(active_index, selection)

    def make_context_point_active(self, _event=None) -> None:
        selection = self._normalize_context_selection()
        if not selection:
            return
        picked = self.context_listbox.curselection()
        if not picked:
            return
        context_idx = picked[0]
        if context_idx >= len(selection):
            return
        target_index = selection[context_idx]
        self.point_listbox.activate(target_index)
        self._set_active_point(target_index, selection)

    def _set_active_point(self, active_index, selection) -> None:
        point = self.points[active_index]
        name = point["name"]
        point_id = point["id"]
        azimuth = int(self.azimuths.get(point_id, 0))
        self.active_point_index = active_index

        self.selected_name_var.set(name)
        self.selected_azimuth_var.set(azimuth)
        self.azimuth_scale.set(azimuth)
        self._mark_context_active(active_index, selection)
        self.status_var.set(f"Контекст: {len(selection)} / {self.max_context_points}. Редактируется: {name}")
        self._draw_preview()

    def on_slider_move(self, value: str) -> None:
        azimuth = int(float(value)) % 360
        self.selected_azimuth_var.set(azimuth)
        self._update_selected_point_azimuth(azimuth)
        self._draw_preview()

    def on_spinbox_change(self) -> None:
        self._sync_spinbox_azimuth()

    def on_spinbox_change_event(self, _event=None) -> None:
        self._sync_spinbox_azimuth()

    def _sync_spinbox_azimuth(self) -> None:
        try:
            azimuth = int(self.selected_azimuth_var.get()) % 360
        except (ValueError, tk.TclError):
            return

        self.selected_azimuth_var.set(azimuth)
        self.azimuth_scale.set(azimuth)
        self._update_selected_point_azimuth(azimuth)
        self._draw_preview()

    def _update_selected_point_azimuth(self, azimuth: int) -> None:
        active_index = self._get_active_index()
        if active_index is None:
            return
        point_id = self.points[active_index]["id"]
        self.azimuths[point_id] = azimuth

    def apply_current_azimuth_to_all(self) -> None:
        if not self.points:
            messagebox.showwarning("Нет точек", "Сначала загрузите точки из KML.")
            return
        azimuth = int(self.selected_azimuth_var.get()) % 360
        for point in self.points:
            self.azimuths[point["id"]] = azimuth
        self.status_var.set(f"Для всех точек установлен азимут: {azimuth}°")
        self._draw_preview()

    def choose_color(self) -> None:
        initial = _kml_to_hex_rgb(self.fill_color_var.get())
        chosen = colorchooser.askcolor(color=initial, title="Выберите цвет сектора")
        if chosen is None or chosen[0] is None:
            return
        r, g, b = [int(v) for v in chosen[0]]
        self.fill_color_var.set(_rgb_to_kml(r, g, b, alpha_hex="3F"))
        self._update_color_preview()

    def _update_color_preview(self) -> None:
        self.color_preview.delete("all")
        rgb_hex = _kml_to_hex_rgb(self.fill_color_var.get())
        self.color_preview.create_rectangle(0, 0, 36, 18, fill=rgb_hex, outline="")

    def on_shape_change(self, *_args) -> None:
        self._draw_preview()

    def on_preview_settings_change(self, _event=None) -> None:
        self._draw_preview()

    def adjust_preview_zoom(self, delta) -> None:
        try:
            current = int(self.preview_zoom_var.get())
        except (ValueError, tk.TclError):
            current = 17
        self.preview_zoom_auto_var.set(False)
        self.preview_zoom_var.set(max(2, min(19, current + delta)))
        self._draw_preview()

    def on_preview_mousewheel(self, event) -> None:
        delta = 1 if event.delta > 0 else -1
        self.adjust_preview_zoom(delta)

    def on_preview_drag_start(self, event) -> None:
        self._preview_is_dragging = True
        self._preview_drag_last_x = event.x
        self._preview_drag_last_y = event.y

    def on_preview_drag_move(self, event) -> None:
        if self._preview_drag_last_x is None or self._preview_drag_last_y is None:
            self._preview_drag_last_x = event.x
            self._preview_drag_last_y = event.y
            return
        dx = event.x - self._preview_drag_last_x
        dy = event.y - self._preview_drag_last_y
        self.preview_pan_x += dx
        self.preview_pan_y += dy
        self._preview_drag_last_x = event.x
        self._preview_drag_last_y = event.y
        self._draw_preview()

    def on_preview_drag_end(self, _event=None) -> None:
        self._preview_is_dragging = False
        self._preview_drag_last_x = None
        self._preview_drag_last_y = None
        self._draw_preview()

    def reset_preview_pan(self, _event=None) -> None:
        self.preview_pan_x = 0.0
        self.preview_pan_y = 0.0
        self._draw_preview()

    def _draw_preview(self) -> None:
        canvas = self.preview_canvas
        canvas.delete("all")
        self._preview_tile_refs = []

        width = int(canvas.winfo_width()) if canvas.winfo_width() > 1 else 260
        height = int(canvas.winfo_height()) if canvas.winfo_height() > 1 else 220
        cx = width / 2
        cy = height / 2 + 8
        radius = min(width, height) * 0.28

        selection = self._normalize_context_selection()
        active_index = self._get_active_index(selection)
        if active_index is None:
            self._draw_fallback_grid(canvas, cx, cy, radius)
            canvas.create_text(cx, cy, text="Выберите точку", fill="#777777")
            return

        point = self.points[active_index]
        center_lon = point["lon"]
        center_lat = point["lat"]

        azimuth = int(self.selected_azimuth_var.get()) % 360
        forward_m = self._safe_positive_int(self.forward_var, 30)
        backward_m = self._safe_positive_int(self.backward_var, 5)
        side_m = self._safe_positive_int(self.side_var, 20)
        max_extent_m = max(forward_m, backward_m, side_m)

        source_name = self.map_source_var.get() if self.map_source_var.get() in MAP_SOURCES else "OSM"
        if self.preview_zoom_auto_var.get():
            zoom = self._estimate_preview_zoom(center_lat, max_extent_m, min(width, height))
            self.preview_zoom_var.set(zoom)
        else:
            zoom = self._safe_preview_zoom_value()
            self.preview_zoom_var.set(zoom)

        map_drawn = self._draw_map_background(
            canvas,
            source_name,
            center_lon,
            center_lat,
            zoom,
            width,
            height,
            allow_network=not self._preview_is_dragging,
        )

        if map_drawn:
            center_world = _lonlat_to_world_pixels(center_lon, center_lat, zoom)
            anchor_x = cx + self.preview_pan_x
            anchor_y = cy + self.preview_pan_y

            # Сначала рисуем контекстные зоны (кроме активной), чтобы активная зона была поверх.
            for idx in selection:
                if idx == active_index:
                    continue
                pt = self.points[idx]
                pt_id = pt["id"]
                pt_az = int(self.azimuths.get(pt_id, 0)) % 360
                ctx_shape = generate_rounded_shape_points(
                    center_lon=pt["lon"],
                    center_lat=pt["lat"],
                    forward_meters=forward_m,
                    backward_meters=backward_m,
                    side_meters=side_m,
                    azimuth_degrees=pt_az,
                    num_points=72,
                )
                ctx_xy = []
                for lon, lat in ctx_shape:
                    px, py = _lonlat_to_world_pixels(lon, lat, zoom)
                    ctx_xy.append((anchor_x + (px - center_world[0]), anchor_y + (py - center_world[1])))
                if ctx_xy:
                    ctx_xy.append(ctx_xy[0])
                    ctx_flat = [coord for pair in ctx_xy for coord in pair]
                    canvas.create_polygon(*ctx_flat, fill="", outline="#7aa6e6", width=1)

            # Показываем контекстные точки вокруг редактируемой.
            for idx in selection:
                pt = self.points[idx]
                px, py = _lonlat_to_world_pixels(pt["lon"], pt["lat"], zoom)
                sx = anchor_x + (px - center_world[0])
                sy = anchor_y + (py - center_world[1])
                r = 5 if idx != active_index else 7
                fill = "#ffffff" if idx != active_index else "#0b5bd3"
                outline = "#0b5bd3" if idx != active_index else "#ffffff"
                canvas.create_oval(sx - r, sy - r, sx + r, sy + r, fill=fill, outline=outline, width=2)

            shape_points = generate_rounded_shape_points(
                center_lon=center_lon,
                center_lat=center_lat,
                forward_meters=forward_m,
                backward_meters=backward_m,
                side_meters=side_m,
                azimuth_degrees=azimuth,
                num_points=72,
            )
            polygon_xy = []
            for lon, lat in shape_points:
                px, py = _lonlat_to_world_pixels(lon, lat, zoom)
                polygon_xy.append((anchor_x + (px - center_world[0]), anchor_y + (py - center_world[1])))
            if polygon_xy:
                polygon_xy.append(polygon_xy[0])
            polygon_flat = [coord for pair in polygon_xy for coord in pair]

            canvas.create_polygon(*polygon_flat, fill="#ff7f7f", outline="#cc3a3a", width=2, stipple="gray25")
            canvas.create_oval(anchor_x - 4, anchor_y - 4, anchor_x + 4, anchor_y + 4, fill="#1f1f1f", outline="")

            center_angle_math = 90.0 - azimuth
            arrow_len = min(width, height) * 0.22
            angle_rad = math.radians(center_angle_math)
            dx = arrow_len * math.cos(angle_rad)
            dy = -arrow_len * math.sin(angle_rad)
            canvas.create_line(anchor_x, anchor_y, anchor_x + dx, anchor_y + dy, fill="#0b5bd3", width=3, arrow=tk.LAST)
            canvas.create_text(
                8,
                8,
                text=f"{source_name} z{zoom} | Azimuth: {azimuth}° | F:{forward_m} B:{backward_m} L/R:{side_m} m | Ctx:{len(selection)}",
                fill="#111111",
                anchor="nw",
            )
            canvas.create_text(width - 6, 6, text="N", fill="#000000", anchor="ne")
            canvas.create_text(
                width - 8,
                height - 8,
                text=MAP_SOURCES[source_name]["attribution"],
                fill="#333333",
                anchor="se",
            )
        else:
            self._draw_fallback_grid(canvas, cx, cy, radius)
            for idx in selection:
                if idx == active_index:
                    continue
                pt = self.points[idx]
                pt_id = pt["id"]
                pt_az = int(self.azimuths.get(pt_id, 0)) % 360
                self._draw_shape_on_plain_preview(
                    canvas,
                    cx,
                    cy,
                    radius,
                    pt_az,
                    forward_m,
                    backward_m,
                    side_m,
                    fill="",
                    outline="#7aa6e6",
                    point_fill="#ffffff",
                )
            self._draw_shape_on_plain_preview(canvas, cx, cy, radius, azimuth, forward_m, backward_m, side_m)
            canvas.create_text(
                cx,
                14,
                text=f"Azimuth: {azimuth}°   F:{forward_m}м B:{backward_m}м L/R:{side_m}м   Ctx:{len(selection)}",
                fill="#333333",
            )
            canvas.create_text(cx, height - 8, text=f"{source_name} недоступна, показан схематичный режим", fill="#777777")

    def _normalize_context_selection(self):
        selection = list(self.point_listbox.curselection())
        if not selection and self.points:
            self.point_listbox.selection_set(0)
            self.point_listbox.activate(0)
            selection = [0]
        if len(selection) <= self.max_context_points:
            return selection

        active = self.point_listbox.index(tk.ACTIVE)
        if active in selection:
            kept = [active] + [idx for idx in selection if idx != active][: self.max_context_points - 1]
        else:
            kept = selection[: self.max_context_points]
        self.point_listbox.selection_clear(0, tk.END)
        for idx in kept:
            self.point_listbox.selection_set(idx)
        if kept:
            self.point_listbox.activate(kept[0])
        self.status_var.set(f"Ограничение контекста: максимум {self.max_context_points} точек.")
        return kept

    def _refresh_context_block(self, selection):
        self.context_listbox.delete(0, tk.END)
        for idx in selection:
            point_name = self.points[idx]["name"] if 0 <= idx < len(self.points) else f"Точка {idx + 1}"
            self.context_listbox.insert(tk.END, point_name)

    def _mark_context_active(self, active_index, selection):
        self.context_listbox.selection_clear(0, tk.END)
        if active_index in selection:
            ctx_idx = selection.index(active_index)
            self.context_listbox.selection_set(ctx_idx)
            self.context_listbox.activate(ctx_idx)

    def _get_active_index(self, selection=None):
        if selection is None:
            selection = list(self.point_listbox.curselection())
        if not selection:
            return None
        # По умолчанию активная точка - первая в контексте.
        if self.active_point_index in selection:
            return self.active_point_index
        return selection[0]

    def _safe_positive_int(self, var_obj, fallback_value) -> int:
        try:
            value = int(var_obj.get())
        except (ValueError, tk.TclError):
            return fallback_value
        return max(1, value)

    def _safe_preview_zoom_value(self) -> int:
        try:
            zoom = int(self.preview_zoom_var.get())
        except (ValueError, tk.TclError):
            return 17
        return max(2, min(19, zoom))

    def _estimate_preview_zoom(self, lat, radius_m, preview_size_px):
        effective_radius_px = max(60, (preview_size_px * 0.32))
        cos_lat = max(0.1, math.cos(math.radians(lat)))
        mpp_target = max(0.2, radius_m / effective_radius_px)
        zoom = math.log2((156543.03392 * cos_lat) / mpp_target)
        return max(12, min(19, int(round(zoom))))

    def _draw_map_background(self, canvas, source_name, center_lon, center_lat, zoom, width, height, allow_network=True):
        center_x, center_y = _lonlat_to_world_pixels(center_lon, center_lat, zoom)
        anchor_x = width / 2 + self.preview_pan_x
        anchor_y = height / 2 + 8 + self.preview_pan_y
        top_left_x = center_x - anchor_x
        top_left_y = center_y - anchor_y
        tile_count = 2 ** zoom

        min_tx = int(math.floor(top_left_x / TILE_SIZE))
        max_tx = int(math.floor((top_left_x + width) / TILE_SIZE))
        min_ty = int(math.floor(top_left_y / TILE_SIZE))
        max_ty = int(math.floor((top_left_y + height) / TILE_SIZE))

        drawn_any = False
        for ty in range(min_ty, max_ty + 1):
            if ty < 0 or ty >= tile_count:
                continue
            for tx in range(min_tx, max_tx + 1):
                wrapped_tx = tx % tile_count
                tile_img = self._load_map_tile(source_name, zoom, wrapped_tx, ty, allow_network=allow_network)
                if tile_img is None:
                    continue
                screen_x = tx * TILE_SIZE - top_left_x
                screen_y = ty * TILE_SIZE - top_left_y
                canvas.create_image(screen_x, screen_y, image=tile_img, anchor="nw")
                self._preview_tile_refs.append(tile_img)
                drawn_any = True
        return drawn_any

    def _load_map_tile(self, source_name, z, x, y, allow_network=True):
        key = (source_name, z, x, y)
        if key in self.tile_cache:
            return self.tile_cache[key]
        tile_path = os.path.join(self.tile_cache_dir, source_name.replace(" ", "_"), str(z), str(x), f"{y}.png")
        if os.path.exists(tile_path):
            try:
                with open(tile_path, "rb") as file:
                    png_bytes = file.read()
                b64 = base64.b64encode(png_bytes)
                img = tk.PhotoImage(data=b64)
                self.tile_cache[key] = img
                return img
            except Exception:
                pass

        if not allow_network:
            return None
        url_template = MAP_SOURCES[source_name]["url"]
        url = url_template.format(z=z, x=x, y=y)
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "KMLGenerator-SectorPreview/1.0 (Tkinter)"},
        )
        try:
            with urllib.request.urlopen(request, timeout=2.0) as response:
                png_bytes = response.read()
        except Exception:
            return None
        try:
            os.makedirs(os.path.dirname(tile_path), exist_ok=True)
            with open(tile_path, "wb") as file:
                file.write(png_bytes)
        except Exception:
            pass
        b64 = base64.b64encode(png_bytes)
        try:
            img = tk.PhotoImage(data=b64)
        except tk.TclError:
            return None
        self.tile_cache[key] = img
        return img

    def _draw_fallback_grid(self, canvas, cx, cy, radius):
        canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, outline="#c4c4c4", width=1)
        canvas.create_line(cx, cy - radius - 16, cx, cy + radius + 6, fill="#e0e0e0")
        canvas.create_line(cx - radius - 16, cy, cx + radius + 16, cy, fill="#e0e0e0")
        canvas.create_text(cx, cy - radius - 20, text="N", fill="#666666")
        canvas.create_text(cx + radius + 20, cy, text="E", fill="#666666")
        canvas.create_text(cx, cy + radius + 18, text="S", fill="#666666")
        canvas.create_text(cx - radius - 20, cy, text="W", fill="#666666")

    def _draw_shape_on_plain_preview(
        self,
        canvas,
        cx,
        cy,
        radius,
        azimuth,
        forward_m,
        backward_m,
        side_m,
        fill="#ff7f7f",
        outline="#cc3a3a",
        point_fill="#333333",
    ):
        points = generate_rounded_shape_local_points(
            forward_meters=forward_m,
            backward_meters=backward_m,
            side_meters=side_m,
            azimuth_degrees=azimuth,
            num_points=72,
        )
        max_extent = max(forward_m, backward_m, side_m)
        scale = radius / max_extent if max_extent > 0 else 1.0
        flat = []
        for east_m, north_m in points:
            flat.append(cx + east_m * scale)
            flat.append(cy - north_m * scale)
        canvas.create_polygon(*flat, fill=fill, outline=outline, width=2)
        canvas.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=point_fill, outline="")
        angle_rad = math.radians(90.0 - azimuth)
        dx = radius * 0.85 * math.cos(angle_rad)
        dy = -radius * 0.85 * math.sin(angle_rad)
        canvas.create_line(cx, cy, cx + dx, cy + dy, fill="#0b5bd3", width=3, arrow=tk.LAST)

    def export_kml(self) -> None:
        if not self.points:
            messagebox.showwarning("Нет точек", "Сначала загрузите точки из KML.")
            return

        output_path = filedialog.asksaveasfilename(
            title="Сохранить KML с секторами",
            defaultextension=".kml",
            initialfile="sectors.kml",
            filetypes=[("KML files", "*.kml"), ("All files", "*.*")]
        )
        if not output_path:
            return

        if self._save_to_path(output_path):
            self.current_file_path = output_path
            self.input_file_var.set(output_path)
            messagebox.showinfo("Готово", f"KML сохранен:\n{output_path}")

    def save_kml(self) -> None:
        if not self.points:
            messagebox.showwarning("Нет точек", "Сначала загрузите точки из KML.")
            return

        save_path = self.current_file_path.strip()
        if not save_path:
            self.export_kml()
            return

        if self._save_to_path(save_path):
            self.input_file_var.set(save_path)
            messagebox.showinfo("Готово", f"KML сохранен:\n{save_path}")

    def _save_to_path(self, output_path: str) -> bool:
        if not self.points:
            messagebox.showwarning("Нет точек", "Сначала загрузите точки из KML.")
            return False

        try:
            forward = int(self.forward_var.get())
            backward = int(self.backward_var.get())
            side = int(self.side_var.get())
        except (ValueError, tk.TclError):
            messagebox.showwarning("Некорректные параметры", "Параметры формы должны быть целыми числами.")
            return False

        if forward <= 0 or backward <= 0 or side <= 0:
            messagebox.showwarning("Некорректные параметры", "Значения вперед/назад/влево-вправо должны быть больше 0.")
            return False

        source_path = self.current_file_path.strip()
        if not source_path:
            messagebox.showwarning("Нет исходного файла", "Сначала выберите и загрузите исходный KML.")
            return False
        if not os.path.exists(source_path):
            messagebox.showwarning("Файл не найден", f"Исходный файл не найден:\n{source_path}")
            return False
        if os.path.abspath(source_path) != os.path.abspath(output_path):
            try:
                shutil.copyfile(source_path, output_path)
            except Exception as exc:
                messagebox.showerror("Ошибка подготовки файла", str(exc))
                return False

        try:
            create_sector_kml(
                points=self.points,
                azimuths=self.azimuths,
                forward_meters=forward,
                backward_meters=backward,
                side_meters=side,
                color_hex=self.fill_color_var.get(),
                output_filename=output_path,
            )
        except Exception as exc:
            messagebox.showerror("Ошибка экспорта", str(exc))
            return False

        self.status_var.set(f"Сохранено: {output_path}")
        return True


def parse_kml_state(kml_file_path: str):
    tree = ET.parse(kml_file_path)
    root = tree.getroot()

    settings = _extract_document_settings(root)
    points = []
    loaded_azimuths = _extract_saved_azimuths(root)
    for idx, placemark in enumerate(root.findall(".//kml:Placemark", KML_NS), start=1):
        point = placemark.find(".//kml:Point", KML_NS)
        if point is None:
            continue
        if _is_legacy_generated_point_placemark(placemark):
            continue

        coords_elem = point.find(".//kml:coordinates", KML_NS)
        if coords_elem is None or not coords_elem.text:
            continue

        coords_text = coords_elem.text.strip().split()[0]
        lon, lat, *_ = coords_text.split(",")

        name_elem = placemark.find(".//kml:name", KML_NS)
        name = name_elem.text.strip() if name_elem is not None and name_elem.text else f"Точка {idx}"
        point_id = _extract_point_id_from_placemark(placemark) or _build_point_id(name, float(lon), float(lat))
        points.append({
            "id": point_id,
            "name": name,
            "lon": float(lon),
            "lat": float(lat),
        })

    return (
        points,
        loaded_azimuths,
        settings.get("forward"),
        settings.get("backward"),
        settings.get("side"),
        settings.get("color"),
    )


def create_sector_kml(points, azimuths, forward_meters, backward_meters, side_meters, color_hex, output_filename):
    tree = ET.parse(output_filename)
    root = tree.getroot()
    ET.register_namespace("", KML_URI)
    document = root.find(".//kml:Document", KML_NS)
    if document is None:
        raise ValueError("В KML не найден элемент Document.")

    _upsert_document_settings(document, forward_meters, backward_meters, side_meters, color_hex.upper())
    _remove_legacy_generated_content(document)
    _remove_generated_sectors(document)
    _upsert_sector_style(document, color_hex.upper())

    for point in points:
        point_id = point["id"]
        name = point["name"]
        lon = point["lon"]
        lat = point["lat"]
        azimuth = float(azimuths.get(point_id, 0.0))

        placemark = ET.SubElement(document, _k("Placemark"))
        ET.SubElement(
            placemark,
            _k("name")
        ).text = f"{name} (F:{int(forward_meters)}м B:{int(backward_meters)}м L/R:{int(side_meters)}м, az={int(azimuth)}°)"
        ET.SubElement(placemark, _k("styleUrl")).text = "#sectorStyle"

        ext = ET.SubElement(placemark, _k("ExtendedData"))
        _add_data_field(ext, "app_source", APP_SOURCE_TAG)
        _add_data_field(ext, "point_id", str(point_id))
        _add_data_field(ext, "azimuth", str(int(azimuth)))

        polygon = ET.SubElement(placemark, _k("Polygon"))
        ET.SubElement(polygon, _k("altitudeMode")).text = "clampToGround"

        outer_boundary = ET.SubElement(polygon, _k("outerBoundaryIs"))
        linear_ring = ET.SubElement(outer_boundary, _k("LinearRing"))
        coords = ET.SubElement(linear_ring, _k("coordinates"))

        sector_points = generate_rounded_shape_points(
            center_lon=lon,
            center_lat=lat,
            forward_meters=forward_meters,
            backward_meters=backward_meters,
            side_meters=side_meters,
            azimuth_degrees=azimuth,
            num_points=72,
        )

        polygon_points = list(sector_points)
        if polygon_points:
            polygon_points.append(polygon_points[0])
        coords.text = " ".join(f"{x},{y},0" for x, y in polygon_points)

    xml_str = ET.tostring(root, encoding="utf-8")
    parsed = minidom.parseString(xml_str)
    pretty_xml = parsed.toprettyxml(indent="  ")

    with open(output_filename, "w", encoding="utf-8") as file:
        file.write(pretty_xml)


def _add_data_field(parent, field_name, field_value):
    data = ET.SubElement(parent, _k("Data"), name=field_name)
    ET.SubElement(data, _k("value")).text = field_value


def _extract_data_values(parent):
    values = {}
    if parent is None:
        return values
    for data in parent.findall("kml:Data", KML_NS):
        name = data.attrib.get("name")
        value_elem = data.find("kml:value", KML_NS)
        if name and value_elem is not None and value_elem.text is not None:
            values[name] = value_elem.text.strip()
    return values


def _extract_document_settings(root):
    doc = root.find(".//kml:Document", KML_NS)
    if doc is None:
        return {}
    ext = doc.find("kml:ExtendedData", KML_NS)
    data_values = _extract_data_values(ext)

    forward = _to_int_or_none(data_values.get("forward"))
    backward = _to_int_or_none(data_values.get("backward"))
    side = _to_int_or_none(data_values.get("side"))
    # Обратная совместимость с более ранним форматом сектора.
    legacy_radius = _to_int_or_none(data_values.get("radius"))
    color = data_values.get("color")
    if not _is_valid_kml_color(color):
        color = _extract_sector_style_color(doc)
    if forward is None and legacy_radius is not None:
        forward = legacy_radius
    if backward is None:
        backward = 5
    if side is None:
        side = 20
    return {"forward": forward, "backward": backward, "side": side, "color": color}


def _extract_sector_style_color(document):
    for style in document.findall("kml:Style", KML_NS):
        if style.attrib.get("id") != "sectorStyle":
            continue
        poly_style = style.find("kml:PolyStyle", KML_NS)
        if poly_style is None:
            continue
        color_elem = poly_style.find("kml:color", KML_NS)
        if color_elem is not None and color_elem.text and _is_valid_kml_color(color_elem.text.strip()):
            return color_elem.text.strip().upper()
    return None


def _extract_azimuth_from_placemark(placemark):
    ext = placemark.find("kml:ExtendedData", KML_NS)
    data_values = _extract_data_values(ext)
    return _to_int_or_none(data_values.get("azimuth"))


def _extract_point_id_from_placemark(placemark):
    ext = placemark.find("kml:ExtendedData", KML_NS)
    data_values = _extract_data_values(ext)
    point_id = data_values.get("point_id")
    if point_id is None:
        return None
    point_id = point_id.strip()
    return point_id if point_id else None


def _to_int_or_none(value):
    if value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _extract_saved_azimuths(root):
    saved = {}
    for placemark in root.findall(".//kml:Placemark", KML_NS):
        if not _is_generated_sector_placemark(placemark):
            continue
        ext = placemark.find("kml:ExtendedData", KML_NS)
        values = _extract_data_values(ext)
        point_id = values.get("point_id")
        azimuth = _to_int_or_none(values.get("azimuth"))
        if point_id and azimuth is not None:
            saved[point_id] = azimuth
    return saved


def _build_point_id(name, lon, lat):
    base = f"{name}|{lon:.8f}|{lat:.8f}"
    digest = hashlib.md5(base.encode("utf-8")).hexdigest()[:12]
    return f"pt_{digest}"


def _find_or_create_extended_data(parent):
    ext = parent.find("kml:ExtendedData", KML_NS)
    if ext is None:
        ext = ET.SubElement(parent, _k("ExtendedData"))
    return ext


def _upsert_data_field(parent, field_name, field_value):
    for data in parent.findall("kml:Data", KML_NS):
        if data.attrib.get("name") == field_name:
            value_elem = data.find("kml:value", KML_NS)
            if value_elem is None:
                value_elem = ET.SubElement(data, _k("value"))
            value_elem.text = field_value
            return
    _add_data_field(parent, field_name, field_value)


def _upsert_document_settings(document, forward_meters, backward_meters, side_meters, color_hex):
    ext = _find_or_create_extended_data(document)
    _upsert_data_field(ext, "app_source", APP_SOURCE_TAG)
    _upsert_data_field(ext, "forward", str(int(forward_meters)))
    _upsert_data_field(ext, "backward", str(int(backward_meters)))
    _upsert_data_field(ext, "side", str(int(side_meters)))
    _upsert_data_field(ext, "color", color_hex)


def _is_generated_sector_placemark(placemark):
    polygon = placemark.find("kml:Polygon", KML_NS)
    if polygon is None:
        return False
    ext = placemark.find("kml:ExtendedData", KML_NS)
    values = _extract_data_values(ext)
    return values.get("app_source") == APP_SOURCE_TAG


def _is_legacy_generated_point_placemark(placemark):
    point = placemark.find("kml:Point", KML_NS)
    if point is None:
        return False
    style_url = placemark.find("kml:styleUrl", KML_NS)
    style_text = style_url.text.strip() if style_url is not None and style_url.text else ""
    if style_text != "#pointStyle":
        return False
    ext = placemark.find("kml:ExtendedData", KML_NS)
    values = _extract_data_values(ext)
    return "point_id" in values and "azimuth" in values


def _remove_legacy_generated_content(document):
    for folder in list(document.findall("kml:Folder", KML_NS)):
        placemarks = folder.findall(".//kml:Placemark", KML_NS)
        if placemarks and all(
            _is_legacy_generated_point_placemark(pm) or _is_generated_sector_placemark(pm)
            for pm in placemarks
        ):
            document.remove(folder)

    point_style_is_used = False
    for placemark in document.findall(".//kml:Placemark", KML_NS):
        style_url = placemark.find("kml:styleUrl", KML_NS)
        style_text = style_url.text.strip() if style_url is not None and style_url.text else ""
        if style_text == "#pointStyle":
            point_style_is_used = True
            break
    if not point_style_is_used:
        for style in list(document.findall("kml:Style", KML_NS)):
            if style.attrib.get("id") == "pointStyle":
                document.remove(style)


def _remove_generated_sectors(document):
    for parent in [document] + list(document.findall(".//kml:Folder", KML_NS)):
        to_remove = []
        for pm in parent.findall("kml:Placemark", KML_NS):
            if _is_generated_sector_placemark(pm):
                to_remove.append(pm)
        for pm in to_remove:
            parent.remove(pm)


def _upsert_sector_style(document, color_hex):
    target_style = None
    for style in document.findall("kml:Style", KML_NS):
        if style.attrib.get("id") == "sectorStyle":
            target_style = style
            break

    if target_style is None:
        target_style = ET.SubElement(document, _k("Style"), id="sectorStyle")

    line_style = target_style.find("kml:LineStyle", KML_NS)
    if line_style is None:
        line_style = ET.SubElement(target_style, _k("LineStyle"))
    line_color = line_style.find("kml:color", KML_NS)
    if line_color is None:
        line_color = ET.SubElement(line_style, _k("color"))
    line_color.text = "ff000000"
    line_width = line_style.find("kml:width", KML_NS)
    if line_width is None:
        line_width = ET.SubElement(line_style, _k("width"))
    line_width.text = "2"

    poly_style = target_style.find("kml:PolyStyle", KML_NS)
    if poly_style is None:
        poly_style = ET.SubElement(target_style, _k("PolyStyle"))
    fill_color = poly_style.find("kml:color", KML_NS)
    if fill_color is None:
        fill_color = ET.SubElement(poly_style, _k("color"))
    fill_color.text = color_hex


def _k(tag_name):
    return f"{{{KML_URI}}}{tag_name}"


def _rgb_to_kml(r, g, b, alpha_hex="3F"):
    return f"{alpha_hex}{b:02X}{g:02X}{r:02X}"


def _kml_to_hex_rgb(kml_color):
    if not _is_valid_kml_color(kml_color):
        return "#FF0000"
    c = kml_color.strip().upper()
    bb = c[2:4]
    gg = c[4:6]
    rr = c[6:8]
    return f"#{rr}{gg}{bb}"


def _is_valid_kml_color(value):
    if not isinstance(value, str):
        return False
    c = value.strip()
    if len(c) != 8:
        return False
    return all(ch in "0123456789ABCDEFabcdef" for ch in c)


def _lonlat_to_world_pixels(lon, lat, zoom):
    lat = max(-85.05112878, min(85.05112878, lat))
    scale = TILE_SIZE * (2 ** zoom)
    x = ((lon + 180.0) / 360.0) * scale
    lat_rad = math.radians(lat)
    y = (1.0 - math.log(math.tan(lat_rad) + (1 / math.cos(lat_rad))) / math.pi) / 2.0 * scale
    return x, y


def generate_rounded_shape_points(
    center_lon,
    center_lat,
    forward_meters,
    backward_meters,
    side_meters,
    azimuth_degrees,
    num_points=72,
):
    local_points = generate_rounded_shape_local_points(
        forward_meters=forward_meters,
        backward_meters=backward_meters,
        side_meters=side_meters,
        azimuth_degrees=azimuth_degrees,
        num_points=num_points,
    )

    lat_deg_to_m = 111000.0
    lon_deg_to_m = 111000.0 * math.cos(math.radians(center_lat))
    if abs(lon_deg_to_m) < 1e-9:
        lon_deg_to_m = 1e-9

    points = []
    for east_m, north_m in local_points:
        dlon = east_m / lon_deg_to_m
        dlat = north_m / lat_deg_to_m
        points.append((center_lon + dlon, center_lat + dlat))
    return points


def generate_rounded_shape_local_points(forward_meters, backward_meters, side_meters, azimuth_degrees, num_points=72):
    points = []
    az_rad = math.radians(azimuth_degrees)
    for i in range(num_points):
        # Угол относительно направления "вперед" (локальная ось X).
        theta = 2.0 * math.pi * i / num_points
        c = math.cos(theta)
        s = math.sin(theta)

        x_extent = forward_meters if c >= 0 else backward_meters
        denom = (c * c) / (x_extent * x_extent) + (s * s) / (side_meters * side_meters)
        r = 1.0 / math.sqrt(max(1e-12, denom))
        x_local = r * c
        y_local = r * s

        # Поворот из локальной системы (X=вперед, Y=вправо) в EN (east,north).
        north_m = x_local * math.cos(az_rad) - y_local * math.sin(az_rad)
        east_m = x_local * math.sin(az_rad) + y_local * math.cos(az_rad)
        points.append((east_m, north_m))
    return points


def main() -> None:
    root = tk.Tk()
    app = SectorKMLApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
