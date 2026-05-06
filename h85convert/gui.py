from __future__ import annotations

import contextlib
import csv
import io
import os
import queue
import subprocess
import threading
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ModuleNotFoundError:
    raise SystemExit("启动失败：当前 Python 缺少 tkinter 图形界面组件。Windows 官方 Python 通常自带 tkinter；Linux 请安装 python3-tk。")

from h85convert.cli import run_conversion
from h85convert.core import ConversionConfig


class H85Gui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("85高程转换助手")
        self.geometry("1040x820")
        self.minsize(940, 720)
        self.q = queue.Queue()
        self.vars = {
            "points": tk.StringVar(),
            "controls": tk.StringVar(),
            "pgm": tk.StringVar(),
            "egm": tk.StringVar(),
            "out_dir": tk.StringVar(value=str(Path.cwd() / "output_85")),
            "coord_type": tk.StringVar(value="cgcs2000-gauss3"),
            "central_meridian": tk.StringVar(value="108"),
            "false_easting": tk.StringVar(value="500000"),
            "false_northing": tk.StringVar(value="0"),
            "decay_distance": tk.StringVar(),
            "clamp_margin": tk.StringVar(value="0.03"),
        }
        self.status_var = tk.StringVar(value="请按步骤选择文件，然后点击开始转换。")
        self.progress_var = tk.DoubleVar(value=0)
        self.auto_open_report_var = tk.BooleanVar(value=True)
        self.manual_controls_text = ""
        self.manual_controls_status = tk.StringVar(value="未手工输入控制点")
        self.run_button = None
        self.latest_report_txt = None
        self.latest_report_docx = None
        self._build()
        self.after(100, self._poll)

    def _build(self):
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        row = self._build_guide(frame, 0)
        row = self._build_file_inputs(frame, row)
        row = self._build_options(frame, row)
        row = self._build_action_buttons(frame, row)
        row = self._build_progress_section(frame, row)
        self._build_log_area(frame, row)

    def _build_guide(self, frame, row):
        guide = ttk.LabelFrame(frame, text="使用步骤")
        guide.grid(row=row, column=0, columnspan=3, sticky="we", pady=(0, 10))
        guide.columnconfigure(0, weight=1)
        guide_text = (
            "1. 选择测量点文件；2. 选择控制点文件或手工输入控制点；"
            "3. 选择PGM/EGM CSV或使用已有N_egm；4. 点击开始转换并查看可靠性报告。"
        )
        ttk.Label(guide, text=guide_text, justify="left", wraplength=900).grid(row=0, column=0, sticky="we", padx=10, pady=8)
        return row + 1

    def _build_file_inputs(self, frame, row):
        files = ttk.LabelFrame(frame, text="一、输入文件")
        files.grid(row=row, column=0, columnspan=3, sticky="we", pady=(0, 10))
        files.columnconfigure(1, weight=1)
        self._file_row(files, 0, "测量点文件", "points", [("CSV/DAT/TXT", "*.csv *.dat *.txt"), ("所有文件", "*.*")], "待转换点：点号、坐标、大地高h")
        self._file_row(files, 1, "控制点文件", "controls", [("CSV/DAT/TXT", "*.csv *.dat *.txt"), ("所有文件", "*.*")], "控制点：点号、坐标、大地高h、已知85高H85")
        ttk.Button(files, text="手工输入控制点", command=self.open_manual_controls).grid(row=1, column=4, sticky="w", padx=8, pady=5)
        ttk.Label(files, textvariable=self.manual_controls_status, foreground="#555555").grid(row=1, column=5, sticky="w", padx=8, pady=5)
        self._file_row(files, 2, "PGM模型", "pgm", [("PGM", "*.pgm"), ("所有文件", "*.*")], "GeographicLib/EGM PGM；和EGM CSV二选一")
        self._file_row(files, 3, "EGM CSV", "egm", [("CSV/TXT", "*.csv *.txt *.dat"), ("所有文件", "*.*")], "x,y,N 或 lon,lat,N；和PGM二选一")
        self._dir_row(files, 4, "输出目录", "out_dir", "转换结果保存位置")
        return row + 1

    def _build_options(self, frame, row):
        pad = {"padx": 8, "pady": 5}
        options = ttk.LabelFrame(frame, text="二、坐标与外推参数")
        options.grid(row=row, column=0, columnspan=3, sticky="we", pady=(0, 10))
        options.columnconfigure(1, weight=1)
        ttk.Label(options, text="坐标类型").grid(row=0, column=0, sticky="e", **pad)
        cb = ttk.Combobox(options, textvariable=self.vars["coord_type"], state="readonly", values=["cgcs2000-gauss3", "lonlat", "xy"])
        cb.grid(row=0, column=1, sticky="we", **pad)
        ttk.Label(options, text="PGM模型使用：国家2000高斯3度带选 cgcs2000-gauss3；经纬度文件选 lonlat；其他投影建议用命令行 --from-crs。", wraplength=520).grid(row=0, column=2, sticky="w", **pad)

        opt_row = 1
        for label, key, hint in [
            ("中央经线", "central_meridian", "例如 108"),
            ("假东", "false_easting", "通常 500000；若已去假东填 0"),
            ("假北", "false_northing", "北半球通常 0"),
            ("外推衰减距离", "decay_distance", "可空，默认=控制点范围对角线/2"),
            ("限幅余量(m)", "clamp_margin", "默认 0.03；填 -1 表示不限幅"),
        ]:
            ttk.Label(options, text=label).grid(row=opt_row, column=0, sticky="e", **pad)
            ttk.Entry(options, textvariable=self.vars[key]).grid(row=opt_row, column=1, sticky="we", **pad)
            ttk.Label(options, text=hint).grid(row=opt_row, column=2, sticky="w", **pad)
            opt_row += 1
        return row + 1

    def _build_action_buttons(self, frame, row):
        pad = {"padx": 8, "pady": 5}
        btns = ttk.Frame(frame)
        btns.grid(row=row, column=0, columnspan=3, sticky="we", **pad)
        self.run_button = ttk.Button(btns, text="开始转换", command=self.run)
        self.run_button.pack(side="left", padx=4)
        ttk.Button(btns, text="打开输出目录", command=self.open_out_dir).pack(side="left", padx=4)
        ttk.Label(btns, textvariable=self.status_var).pack(side="left", padx=14)
        return row + 1

    def _build_progress_section(self, frame, row):
        progress_frame = ttk.LabelFrame(frame, text="三、转换进度与可靠性报告")
        progress_frame.grid(row=row, column=0, columnspan=3, sticky="we", pady=(0, 8))
        progress_frame.columnconfigure(1, weight=1)
        ttk.Label(progress_frame, text="进度").grid(row=0, column=0, sticky="e", padx=8, pady=5)
        ttk.Progressbar(progress_frame, variable=self.progress_var, maximum=100).grid(row=0, column=1, sticky="we", padx=8, pady=5)
        ttk.Checkbutton(progress_frame, text="完成后自动打开Word可靠性报告", variable=self.auto_open_report_var).grid(row=0, column=2, sticky="w", padx=8, pady=5)
        report_buttons = ttk.Frame(progress_frame)
        report_buttons.grid(row=1, column=0, columnspan=3, sticky="we", padx=8, pady=5)
        ttk.Button(report_buttons, text="打开Word可靠性报告", command=self.open_word_report).pack(side="left", padx=4)
        ttk.Button(report_buttons, text="打开TXT可靠性报告", command=self.open_txt_report).pack(side="left", padx=4)
        ttk.Label(report_buttons, text="报告会直接给出：可采用 / 谨慎采用 / 不建议采用，以及原因。", foreground="#555555").pack(side="left", padx=12)
        return row + 1

    def _build_log_area(self, frame, row):
        pad = {"padx": 8, "pady": 5}
        self.log = tk.Text(frame, height=10)
        self.log.grid(row=row, column=0, columnspan=3, sticky="nsew", **pad)
        frame.rowconfigure(row, weight=1)

    def _file_row(self, parent, row, label, key, filetypes, hint):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=8, pady=5)
        ttk.Entry(parent, textvariable=self.vars[key]).grid(row=row, column=1, sticky="we", padx=8, pady=5)
        ttk.Button(parent, text="选择", command=lambda: self._choose_file(key, filetypes)).grid(row=row, column=2, sticky="w", padx=8, pady=5)
        ttk.Label(parent, text=hint, foreground="#555555").grid(row=row, column=3, sticky="w", padx=8, pady=5)

    def _dir_row(self, parent, row, label, key, hint):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=8, pady=5)
        ttk.Entry(parent, textvariable=self.vars[key]).grid(row=row, column=1, sticky="we", padx=8, pady=5)
        ttk.Button(parent, text="选择", command=lambda: self._choose_dir(key)).grid(row=row, column=2, sticky="w", padx=8, pady=5)
        ttk.Label(parent, text=hint, foreground="#555555").grid(row=row, column=3, sticky="w", padx=8, pady=5)

    def _choose_file(self, key, filetypes):
        p = filedialog.askopenfilename(filetypes=filetypes)
        if p:
            self.vars[key].set(p)

    def _choose_dir(self, key):
        p = filedialog.askdirectory()
        if p:
            self.vars[key].set(p)

    def append(self, text):
        self.log.insert("end", text + "\n")
        self.log.see("end")

    def open_manual_controls(self):
        win = tk.Toplevel(self)
        win.title("手工输入控制点")
        win.geometry("980x620")
        win.transient(self)
        win.grab_set()

        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        guide = (
            "每个控制点一行，每个参数一个格子。\n"
            "N_egm 可选；如果不选择PGM/EGM CSV，则必须填写 N_egm。\n"
            "至少输入3个控制点，建议4个或更多，并尽量包围测量点。"
        )
        ttk.Label(frame, text=guide, justify="left", wraplength=820).grid(row=0, column=0, sticky="we", pady=(0, 8))

        toolbar = ttk.Frame(frame)
        toolbar.grid(row=1, column=0, sticky="we", pady=(0, 8))

        table_outer = ttk.Frame(frame)
        table_outer.grid(row=2, column=0, sticky="nsew")
        table_outer.columnconfigure(0, weight=1)
        table_outer.rowconfigure(0, weight=1)

        canvas = tk.Canvas(table_outer, highlightthickness=0)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll_y = ttk.Scrollbar(table_outer, orient="vertical", command=canvas.yview)
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x = ttk.Scrollbar(table_outer, orient="horizontal", command=canvas.xview)
        scroll_x.grid(row=1, column=0, sticky="we")
        canvas.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)

        table = ttk.Frame(canvas)
        table_window = canvas.create_window((0, 0), window=table, anchor="nw")

        def update_scroll_region(_event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def update_table_width(event):
            canvas.itemconfigure(table_window, width=max(event.width, table.winfo_reqwidth()))

        table.bind("<Configure>", update_scroll_region)
        canvas.bind("<Configure>", update_table_width)

        columns = [
            ("id", "点号", 14),
            ("x", "X坐标/经度", 16),
            ("y", "Y坐标/纬度", 16),
            ("h", "大地高h", 14),
            ("H85", "已知85高程", 14),
            ("N_egm", "N_egm可选", 14),
        ]
        for col_index, (_, title, _width) in enumerate(columns):
            ttk.Label(table, text=title).grid(row=0, column=col_index, sticky="we", padx=3, pady=3)
            table.columnconfigure(col_index, weight=1)
        ttk.Label(table, text="操作").grid(row=0, column=len(columns), sticky="we", padx=3, pady=3)

        entry_rows = []

        def rows_to_text(rows):
            lines = ["id,x,y,h,H85,N_egm"]
            for row in rows:
                values = [str(row.get(key, "")) for key, _, _ in columns]
                lines.append(",".join(values))
            return "\n".join(lines)

        def current_grid_rows(include_blank=False):
            rows = []
            for entries in entry_rows:
                values = {key: entries[key].get().strip() for key, _, _ in columns}
                if include_blank or any(values.values()):
                    rows.append(values)
            return rows

        def render_table_rows():
            for row_index, entries in enumerate(entry_rows, start=1):
                for col_index, (key, _title, width) in enumerate(columns):
                    entry = entries.get(key)
                    if entry is None:
                        entry = ttk.Entry(table, width=width)
                        entries[key] = entry
                    entry.grid(row=row_index, column=col_index, sticky="we", padx=3, pady=3)
                delete_button = entries.get("_delete")
                if delete_button is None:
                    delete_button = ttk.Button(table, text="删除", width=6, command=lambda e=entries: delete_row(e))
                    entries["_delete"] = delete_button
                delete_button.grid(row=row_index, column=len(columns), sticky="we", padx=3, pady=3)
            update_scroll_region()

        def add_row(values=None):
            entries = {}
            for key, _title, _width in columns:
                entries[key] = ttk.Entry(table)
                if values and values.get(key) not in {None, ""}:
                    entries[key].insert(0, str(values.get(key)))
            entry_rows.append(entries)
            render_table_rows()

        def delete_row(entries):
            for widget in entries.values():
                widget.destroy()
            if entries in entry_rows:
                entry_rows.remove(entries)
            render_table_rows()
            status.set(f"当前 {len(current_grid_rows())} 个非空控制点。")

        def clear_grid():
            for entries in list(entry_rows):
                for widget in entries.values():
                    widget.destroy()
            entry_rows.clear()
            self.manual_controls_text = ""
            self.manual_controls_status.set("未手工输入控制点")
            for _ in range(4):
                add_row()
            status.set("已清空，可重新输入。")

        def load_rows_to_grid(rows):
            for entries in list(entry_rows):
                for widget in entries.values():
                    widget.destroy()
            entry_rows.clear()
            for row in rows:
                add_row(row)
            while len(entry_rows) < 4:
                add_row()
            status.set(f"已填入 {len(rows)} 个控制点。")

        status = tk.StringVar(value="可逐格输入，也可以从 Excel 复制多列后点击“粘贴填表”。")
        ttk.Label(frame, textvariable=status, foreground="#555555").grid(row=3, column=0, sticky="w", pady=(8, 0))

        default_rows = [
            {"id": "K1", "x": "592000", "y": "2960000", "h": "390.123", "H85": "361.950", "N_egm": "28.100"},
            {"id": "K2", "x": "593000", "y": "2960000", "h": "389.888", "H85": "361.730", "N_egm": "28.110"},
            {"id": "K3", "x": "592000", "y": "2961000", "h": "391.020", "H85": "362.860", "N_egm": "28.090"},
            {"id": "K4", "x": "593000", "y": "2961000", "h": "390.600", "H85": "362.430", "N_egm": "28.120"},
        ]
        if self.manual_controls_text.strip():
            try:
                default_rows = self.parse_manual_controls(self.manual_controls_text)
            except ValueError:
                pass
        load_rows_to_grid(default_rows)

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, sticky="we", pady=(10, 0))

        def validate_rows():
            raw = rows_to_text(current_grid_rows())
            try:
                rows = self.parse_manual_controls(raw)
            except ValueError as exc:
                status.set(str(exc))
                messagebox.showerror("控制点格式错误", str(exc), parent=win)
                return None
            status.set(f"已识别 {len(rows)} 个控制点。")
            return rows

        def save_and_close():
            rows = validate_rows()
            if rows is None:
                return
            self.manual_controls_text = rows_to_text(rows)
            self.vars["controls"].set("")
            self.manual_controls_status.set(f"已手工输入 {len(rows)} 个控制点")
            win.destroy()

        def paste_from_text():
            paste_win = tk.Toplevel(win)
            paste_win.title("从Excel或文本粘贴控制点")
            paste_win.geometry("760x420")
            paste_win.transient(win)
            paste_win.grab_set()
            paste_frame = ttk.Frame(paste_win, padding=12)
            paste_frame.pack(fill="both", expand=True)
            paste_frame.columnconfigure(0, weight=1)
            paste_frame.rowconfigure(1, weight=1)
            ttk.Label(
                paste_frame,
                text="从 Excel 复制控制点区域后粘贴到这里。字段顺序：点号, X, Y, 大地高h, 已知85高程, N_egm可选。",
                wraplength=720,
            ).grid(row=0, column=0, sticky="we", pady=(0, 8))
            paste_text = tk.Text(paste_frame, height=14, wrap="none")
            paste_text.grid(row=1, column=0, sticky="nsew")
            paste_status = tk.StringVar(value="粘贴后点击“填入表格”。")
            ttk.Label(paste_frame, textvariable=paste_status, foreground="#555555").grid(row=2, column=0, sticky="w", pady=(8, 0))
            paste_buttons = ttk.Frame(paste_frame)
            paste_buttons.grid(row=3, column=0, sticky="we", pady=(10, 0))

            def apply_paste():
                raw = paste_text.get("1.0", "end").strip()
                try:
                    rows = self.parse_manual_controls(raw)
                except ValueError as exc:
                    paste_status.set(str(exc))
                    messagebox.showerror("粘贴内容格式错误", str(exc), parent=paste_win)
                    return
                load_rows_to_grid(rows)
                paste_win.destroy()

            ttk.Button(paste_buttons, text="填入表格", command=apply_paste).pack(side="left", padx=4)
            ttk.Button(paste_buttons, text="取消", command=paste_win.destroy).pack(side="right", padx=4)

        ttk.Button(toolbar, text="增加一行", command=lambda: add_row()).pack(side="left", padx=4)
        ttk.Button(toolbar, text="粘贴填表", command=paste_from_text).pack(side="left", padx=4)
        ttk.Button(toolbar, text="清空表格", command=clear_grid).pack(side="left", padx=4)
        ttk.Button(buttons, text="检查格式", command=validate_rows).pack(side="left", padx=4)
        ttk.Button(buttons, text="保存并使用这些控制点", command=save_and_close).pack(side="left", padx=4)
        ttk.Button(buttons, text="取消", command=win.destroy).pack(side="right", padx=4)

    def parse_manual_controls(self, raw_text):
        lines = []
        for raw in raw_text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("//"):
                continue
            if "," in line:
                row = [cell.strip() for cell in next(csv.reader([line]))]
            elif "\t" in line:
                row = [cell.strip() for cell in line.split("\t")]
            else:
                row = line.split()
            lines.append(row)
        if not lines:
            raise ValueError("请至少输入3个控制点。")

        first = [cell.strip().lower() for cell in lines[0]]
        header_words = {
            "id", "name", "点号", "点名", "编号",
            "x", "y", "东坐标", "北坐标", "经度", "纬度",
            "h", "大地高", "椭球高", "gnss高",
            "h85", "85", "85高", "国家85", "正常高", "已知85高程",
            "n", "n_egm", "egm", "高程异常",
        }
        has_header = any(cell in header_words for cell in first)
        rows = lines[1:] if has_header else lines
        if len(rows) < 3:
            raise ValueError("控制点至少需要3个；建议4个或更多。")

        parsed = []
        for index, row in enumerate(rows, start=2 if has_header else 1):
            if len(row) < 5:
                raise ValueError(f"第 {index} 行字段不足，应为：点号,x,y,h,H85,N_egm可选")
            try:
                parsed.append({
                    "id": row[0] or f"K{index}",
                    "x": float(row[1]),
                    "y": float(row[2]),
                    "h": float(row[3]),
                    "H85": float(row[4]),
                    "N_egm": "" if len(row) < 6 or row[5] == "" else float(row[5]),
                })
            except ValueError as exc:
                raise ValueError(f"第 {index} 行存在非数字坐标或高程，请检查：{','.join(row)}") from exc
        return parsed

    def write_manual_controls_file(self):
        if not self.manual_controls_text.strip():
            return None
        rows = self.parse_manual_controls(self.manual_controls_text)
        out_dir = Path(self.vars["out_dir"].get() or Path.cwd())
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "手工输入控制点_临时.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=["id", "x", "y", "h", "H85", "N_egm"])
            writer.writeheader()
            writer.writerows(rows)
        return path

    def build_config(self) -> ConversionConfig:
        controls_path = self.write_manual_controls_file() if self.manual_controls_text.strip() else self.vars["controls"].get()
        decay_str = self.vars["decay_distance"].get().strip()
        clamp_str = self.vars["clamp_margin"].get().strip()
        coord_type = self.vars["coord_type"].get()
        return ConversionConfig(
            points=self.vars["points"].get(),
            controls=str(controls_path),
            out_dir=self.vars["out_dir"].get(),
            pgm=self.vars["pgm"].get() or None,
            egm=self.vars["egm"].get() or None,
            coord_type=coord_type,
            central_meridian=float(self.vars["central_meridian"].get()) if coord_type == "cgcs2000-gauss3" and self.vars["central_meridian"].get().strip() else None,
            false_easting=float(self.vars["false_easting"].get()) if self.vars["false_easting"].get().strip() else 500000.0,
            false_northing=float(self.vars["false_northing"].get()) if self.vars["false_northing"].get().strip() else 0.0,
            decay_distance=float(decay_str) if decay_str else None,
            clamp_margin=float(clamp_str) if clamp_str else 0.03,
        )

    def run(self):
        if not self.vars["points"].get():
            messagebox.showerror("缺少文件", "请选择测量点文件")
            return
        if not self.vars["controls"].get() and not self.manual_controls_text.strip():
            messagebox.showerror("缺少控制点", "请选择控制点文件，或点击“手工输入控制点”输入控制点。")
            return
        if not self.vars["out_dir"].get():
            messagebox.showerror("缺少输出目录", "请选择输出目录")
            return
        if self.vars["pgm"].get() and self.vars["egm"].get():
            messagebox.showerror("EGM来源冲突", "PGM模型和EGM CSV只能选择一个。")
            return
        if not self._validate_coord_params():
            return
        if not self.vars["pgm"].get() and not self.vars["egm"].get():
            ok = messagebox.askyesno(
                "未选择EGM模型",
                "如果测量点和控制点文件都已经包含 N_egm 列，可以继续。\n\n确认继续吗？",
            )
            if not ok:
                return
        self.append("开始转换...")
        self.progress_var.set(0)
        cfg = self.build_config()
        self.append(f"参数: points={cfg.points} controls={cfg.controls} {cfg.coord_type}")
        self.status_var.set("正在转换，请稍候...")
        if self.run_button is not None:
            self.run_button.configure(state="disabled")
        threading.Thread(target=self._worker, args=(cfg,), daemon=True).start()

    def _validate_coord_params(self):
        coord_type = self.vars["coord_type"].get()
        if coord_type == "cgcs2000-gauss3":
            cm = self.vars["central_meridian"].get().strip()
            if not cm:
                messagebox.showerror("参数缺失", "CGCS2000高斯3度带必须提供中央经线（例如 108）。")
                return False
            try:
                cm_val = float(cm)
                if not 73 <= cm_val <= 135:
                    messagebox.showwarning("中央经线异常", f"中央经线 {cm_val} 不在中国境内常用范围(73~135)，请确认是否正确。")
            except ValueError:
                messagebox.showerror("参数格式错误", f"中央经线必须是数字: {cm}")
                return False
        if coord_type == "lonlat" and not self.vars["pgm"].get():
            messagebox.showwarning("坐标模式提示", "坐标类型选择了“经纬度”，但未选择PGM模型。请确认您的输入文件已经是经纬度格式，且点文件和控制点文件包含 N_egm 列。")
        return True

    def _worker(self, cfg: ConversionConfig):
        buffer = io.StringIO()
        try:
            out_dir = Path(cfg.out_dir)
            self.latest_report_txt = out_dir / "reliability_report.txt"
            self.latest_report_docx = out_dir / "可靠性分析报告.docx"

            def progress(percent, message):
                self.q.put(("progress", (percent, message)))

            with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                result_count, control_count, outside_count = run_conversion(cfg, progress=progress)
            summary = (
                buffer.getvalue()
                + f"\n转换完成。\n转换点数：{result_count}；控制点数：{control_count}；控制范围外点数：{outside_count}\n"
                + f"Word报告：{self.latest_report_docx}\nTXT报告：{self.latest_report_txt}"
            )
            self.q.put(("ok", summary))
        except Exception as e:
            detail = buffer.getvalue()
            message = f"{detail}\n{e}" if detail else str(e)
            self.q.put(("err", message))

    def _poll(self):
        try:
            while True:
                typ, msg = self.q.get_nowait()
                if typ == "progress":
                    percent, message = msg
                    self.progress_var.set(percent)
                    self.status_var.set(message)
                    self.append(f"[{percent}%] {message}")
                elif typ == "err":
                    self.append(msg)
                    if self.run_button is not None:
                        self.run_button.configure(state="normal")
                    self.status_var.set("转换失败，请查看日志。")
                    self.progress_var.set(0)
                    messagebox.showerror("转换失败", msg)
                elif typ == "ok":
                    self.append(msg)
                    if self.run_button is not None:
                        self.run_button.configure(state="normal")
                    self.progress_var.set(100)
                    self.status_var.set("转换完成。")
                    if self.auto_open_report_var.get():
                        self.open_word_report()
                    messagebox.showinfo("完成", "转换完成。请优先查看Word可靠性报告，确认结果是否可用。")
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def open_path(self, path):
        if not path:
            messagebox.showinfo("没有报告", "请先完成一次转换。")
            return
        p = Path(path)
        if not p.exists():
            messagebox.showinfo("文件不存在", f"未找到文件：{p}")
            return
        if os.name == "nt":
            os.startfile(p)
        else:
            subprocess.Popen(["xdg-open", str(p)])

    def open_word_report(self):
        path = self.latest_report_docx or (Path(self.vars["out_dir"].get()) / "可靠性分析报告.docx")
        self.open_path(path)

    def open_txt_report(self):
        path = self.latest_report_txt or (Path(self.vars["out_dir"].get()) / "reliability_report.txt")
        self.open_path(path)

    def open_out_dir(self):
        p = self.vars["out_dir"].get()
        if not p:
            return
        Path(p).mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(p)
        else:
            subprocess.Popen(["xdg-open", p])


def main():
    H85Gui().mainloop()


if __name__ == "__main__":
    main()
