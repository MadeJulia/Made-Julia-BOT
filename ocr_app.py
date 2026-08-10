"""
Villa Order Studio - OCR + AI Order Assistant (satu jendela, dua panel)
=========================================================================
Panel kiri "Input & Extraction": upload gambar/PDF -> OCR otomatis jalan
langsung -> hasil teks bisa diedit.
Panel kanan "AI Data Assembly & Review": susun data dengan AI, edit
tabel, kirim ke Google Sheet + Drive.

Top bar (selalu terlihat): nama profil aktif + tombol ganti profil cepat,
checkbox Mode Otomatis, tombol Pengaturan.

Cara install dependency:
    pip install paddlepaddle paddleocr pillow pymupdf requests
"""

import json
import os
import shutil
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk

from style import apply_modern_style, COLORS
from app_config import load_config, save_config, list_profile_names
from ai_window import SettingsDialog, AIPanel

OCR_LANG = "id"
PDF_RENDER_DPI = 200


class MainApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Villa Order Studio")
        self.root.geometry("1360x860")

        self.config_data = load_config()
        apply_modern_style(root)

        self.ocr_engine = None
        self.current_image_path = None
        self.current_pdf_pages = []
        self.preview_photo = None
        self.auto_mode_var = tk.BooleanVar(value=False)

        self._build_topbar()
        self._build_main_area()

    # ------------------------------------------------------------------
    # Top bar
    # ------------------------------------------------------------------
    def _build_topbar(self):
        bar = tk.Frame(self.root, bg=COLORS["bg"], padx=24, pady=16)
        bar.pack(side=tk.TOP, fill=tk.X)

        tk.Label(
            bar, text="🏝️  Villa Order Studio", bg=COLORS["bg"], fg=COLORS["text"],
            font=("Segoe UI", 16, "bold"),
        ).pack(side=tk.LEFT)

        right = tk.Frame(bar, bg=COLORS["bg"])
        right.pack(side=tk.RIGHT)

        ttk.Checkbutton(right, text="⚡ Mode Otomatis", variable=self.auto_mode_var).pack(
            side=tk.LEFT, padx=(0, 16)
        )

        tk.Label(right, text="Profil:", bg=COLORS["bg"], fg=COLORS["text_light"], font=("Segoe UI", 10)).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self.profile_label_var = tk.StringVar()
        tk.Label(
            right, textvariable=self.profile_label_var, bg=COLORS["bg"], fg=COLORS["text"],
            font=("Segoe UI", 10, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 10))

        ttk.Button(right, text="👤", style="Icon.TButton", width=3, command=self._open_profile_menu).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(right, text="⚙", style="Icon.TButton", width=3, command=self.open_settings).pack(
            side=tk.LEFT
        )

        self._refresh_profile_label()

    def _refresh_profile_label(self):
        self.profile_label_var.set(self.config_data.get("active_profile", "Default"))

    def _open_profile_menu(self):
        menu = tk.Menu(self.root, tearoff=0)
        active = self.config_data.get("active_profile", "Default")
        for name in list_profile_names(self.config_data):
            label = f"✓ {name}" if name == active else f"    {name}"
            menu.add_command(label=label, command=lambda n=name: self._quick_switch_profile(n))
        menu.add_separator()
        menu.add_command(label="Kelola profil (Pengaturan)...", command=self.open_settings)

        x = self.root.winfo_pointerx()
        y = self.root.winfo_pointery()
        menu.tk_popup(x, y)

    def _quick_switch_profile(self, name):
        if name == self.config_data.get("active_profile"):
            return
        self.config_data["active_profile"] = name
        save_config(self.config_data)
        self._refresh_profile_label()
        self.ai_panel.on_config_updated(self.config_data)

    def open_settings(self):
        SettingsDialog(self.root, self.config_data, self._on_settings_saved)

    def _on_settings_saved(self, new_config):
        self.config_data = new_config
        self._refresh_profile_label()
        self.ai_panel.on_config_updated(new_config)

    # ------------------------------------------------------------------
    # Area utama: 2 panel berdampingan
    # ------------------------------------------------------------------
    def _build_main_area(self):
        main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 24))

        left_card = ttk.Frame(main_pane, style="Surface.TFrame", padding=20)
        right_card = ttk.Frame(main_pane, style="Surface.TFrame")

        main_pane.add(left_card, weight=2)
        main_pane.add(right_card, weight=3)

        self._build_input_panel(left_card)

        self.ai_panel = AIPanel(
            right_card, config_data=self.config_data, get_ocr_state=self._get_ocr_state
        )
        self.ai_panel.pack(fill=tk.BOTH, expand=True)

    def _get_ocr_state(self):
        text = self.text_editor.get("1.0", tk.END).strip()
        return text, self.current_image_path

    # ------------------------------------------------------------------
    # Panel kiri: Input & Extraction
    # ------------------------------------------------------------------
    def _build_input_panel(self, parent):
        ttk.Label(parent, text="Input & Extraction", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(parent, text="Langkah 1: Unggah & Ekstrak Data", style="SubHeading.TLabel").pack(
            anchor="w", pady=(0, 14)
        )

        # --- Dropzone (klik untuk upload gambar/PDF, otomatis jalankan OCR) ---
        self.dropzone = tk.Canvas(
            parent, bg=COLORS["surface_alt"], highlightthickness=0, height=230, cursor="hand2"
        )
        self.dropzone.pack(fill=tk.X, pady=(0, 14))
        self.dropzone.bind("<Button-1>", lambda e: self.pick_file())
        self.dropzone.bind("<Configure>", lambda e: self._redraw_dropzone())

        # --- Teks OCR ---
        ttk.Label(parent, text="OCR Text", style="SubHeading.TLabel").pack(anchor="w", pady=(0, 6))

        text_container = tk.Frame(parent, bg=COLORS["surface_alt"])
        text_container.pack(fill=tk.BOTH, expand=True)
        self.text_editor = tk.Text(
            text_container, wrap=tk.WORD, undo=True, font=("Consolas", 10),
            relief=tk.FLAT, bg=COLORS["surface_alt"], padx=10, pady=10,
        )
        scroll_y = ttk.Scrollbar(text_container, orient=tk.VERTICAL, command=self.text_editor.yview)
        self.text_editor.configure(yscrollcommand=scroll_y.set)
        self.text_editor.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        self.text_editor.insert(
            "1.0",
            "Teks hasil OCR akan muncul di sini secara otomatis setelah Anda "
            "upload gambar atau PDF di atas.",
        )
        self._placeholder_active = True
        self.text_editor.bind("<FocusIn>", self._clear_placeholder)

        # --- Tombol kecil bawah ---
        small_btn_row = ttk.Frame(parent)
        small_btn_row.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(
            small_btn_row, text="💾 Simpan Teks", style="Secondary.TButton", command=self.save_text
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            small_btn_row, text="🔄 Ulangi OCR", style="Secondary.TButton", command=self.run_ocr_thread
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            small_btn_row, text="🗑 Bersihkan", style="Secondary.TButton", command=self.clear_all
        ).pack(side=tk.LEFT)

        self.status_var = tk.StringVar(value="Siap. Klik area di atas untuk upload.")
        ttk.Label(small_btn_row, textvariable=self.status_var, style="Muted.TLabel").pack(
            side=tk.LEFT, padx=12
        )

        self.progress = ttk.Progressbar(parent, mode="indeterminate")
        self.progress.pack(fill=tk.X, pady=(10, 0))

        self._redraw_dropzone()

    def _clear_placeholder(self, _event=None):
        if self._placeholder_active:
            self.text_editor.delete("1.0", tk.END)
            self._placeholder_active = False

    # ------------------------------------------------------------------
    # Dropzone: gambar disini kalau ada, atau prompt upload
    # ------------------------------------------------------------------
    def _redraw_dropzone(self):
        self.dropzone.delete("all")
        w = self.dropzone.winfo_width() or 400
        h = self.dropzone.winfo_height() or 230

        if self.current_image_path and os.path.exists(self.current_image_path):
            try:
                img = Image.open(self.current_image_path)
                img_ratio = img.width / img.height
                canvas_ratio = w / h
                if img_ratio > canvas_ratio:
                    new_w, new_h = w - 16, int((w - 16) / img_ratio)
                else:
                    new_h, new_w = h - 16, int((h - 16) * img_ratio)
                img_resized = img.resize((max(new_w, 1), max(new_h, 1)))
                self.preview_photo = ImageTk.PhotoImage(img_resized)
                self.dropzone.create_image(w // 2, h // 2, image=self.preview_photo, anchor=tk.CENTER)
                return
            except Exception:
                pass

        # placeholder (belum ada gambar)
        self.dropzone.create_rectangle(
            10, 10, w - 10, h - 10, outline=COLORS["secondary_dark"], width=2, dash=(6, 4)
        )
        self.dropzone.create_text(
            w // 2, h // 2 - 30, text="⬆", font=("Segoe UI", 28), fill=COLORS["text_light"]
        )
        self.dropzone.create_text(
            w // 2, h // 2 + 12, text="Upload Gambar / PDF & Mulai OCR",
            font=("Segoe UI", 12, "bold"), fill=COLORS["text"],
        )
        self.dropzone.create_text(
            w // 2, h // 2 + 34, text="Klik di sini untuk pilih file dari komputer",
            font=("Segoe UI", 9), fill=COLORS["text_light"],
        )

    # ------------------------------------------------------------------
    # Aksi: pilih file (gambar atau PDF, auto-detect) -> langsung OCR
    # ------------------------------------------------------------------
    def pick_file(self):
        path = filedialog.askopenfilename(
            title="Pilih gambar atau PDF",
            filetypes=[
                ("Gambar & PDF", "*.png *.jpg *.jpeg *.bmp *.tiff *.tif *.pdf"),
                ("Gambar", "*.png *.jpg *.jpeg *.bmp *.tiff *.tif"),
                ("PDF", "*.pdf"),
                ("Semua file", "*.*"),
            ],
        )
        if not path:
            return

        if path.lower().endswith(".pdf"):
            self._load_pdf(path)
        else:
            self.current_image_path = path
            self.current_pdf_pages = []
            self._redraw_dropzone()
            self.status_var.set(f"Gambar dimuat: {os.path.basename(path)}")

        # langsung jalankan OCR otomatis setelah file dipilih
        self.run_ocr_thread()

    def _load_pdf(self, path):
        try:
            import fitz  # PyMuPDF
        except ImportError:
            messagebox.showerror(
                "Modul belum terinstall",
                "Untuk membuka PDF, install dulu PyMuPDF:\n\npip install pymupdf",
            )
            return

        self.status_var.set("Mengonversi halaman PDF menjadi gambar...")
        self.root.update_idletasks()

        doc = fitz.open(path)
        temp_dir = os.path.join(os.path.dirname(path), ".ocr_tmp_pages")
        os.makedirs(temp_dir, exist_ok=True)

        zoom = PDF_RENDER_DPI / 72
        matrix = fitz.Matrix(zoom, zoom)

        page_paths = []
        for i, page in enumerate(doc):
            pix = page.get_pixmap(matrix=matrix)
            out_path = os.path.join(temp_dir, f"page_{i + 1}.png")
            pix.save(out_path)
            page_paths.append(out_path)
        doc.close()

        if not page_paths:
            messagebox.showwarning("Kosong", "PDF tidak memiliki halaman.")
            return

        self.current_pdf_pages = page_paths
        self.current_image_path = page_paths[0]
        self._redraw_dropzone()
        self.status_var.set(f"PDF dimuat ({len(page_paths)} halaman).")

    # ------------------------------------------------------------------
    # Aksi: OCR
    # ------------------------------------------------------------------
    def run_ocr_thread(self):
        if not self.current_image_path and not self.current_pdf_pages:
            messagebox.showinfo("Belum ada file", "Silakan upload gambar atau PDF terlebih dahulu.")
            return

        self.progress.start(10)
        self.status_var.set("Memproses OCR, mohon tunggu...")
        thread = threading.Thread(target=self._run_ocr, daemon=True)
        thread.start()

    def _get_engine(self):
        if self.ocr_engine is None:
            from paddleocr import PaddleOCR

            try:
                self.ocr_engine = PaddleOCR(
                    lang=OCR_LANG, use_doc_orientation_classify=False,
                    use_doc_unwarping=False, use_textline_orientation=True,
                    enable_mkldnn=False,
                )
            except TypeError:
                try:
                    self.ocr_engine = PaddleOCR(
                        lang=OCR_LANG, use_doc_orientation_classify=False,
                        use_doc_unwarping=False, use_textline_orientation=True,
                    )
                except TypeError:
                    self.ocr_engine = PaddleOCR(use_angle_cls=True, lang=OCR_LANG)
        return self.ocr_engine

    def _extract_texts(self, engine, image_path):
        if hasattr(engine, "predict"):
            result = engine.predict(image_path)
            lines = []
            tmp_dir = tempfile.mkdtemp()
            try:
                for res in result:
                    res.save_to_json(tmp_dir)
                for fname in os.listdir(tmp_dir):
                    if not fname.endswith(".json"):
                        continue
                    with open(os.path.join(tmp_dir, fname), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    inner = data.get("res", data) if isinstance(data, dict) else data
                    lines.extend(inner.get("rec_texts", []))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            return lines
        else:
            result = engine.ocr(image_path, cls=True)
            lines = []
            for line_group in result:
                if not line_group:
                    continue
                for line in line_group:
                    lines.append(line[1][0])
            return lines

    def _run_ocr(self):
        try:
            engine = self._get_engine()
            pages = self.current_pdf_pages if self.current_pdf_pages else [self.current_image_path]

            all_text = []
            for idx, page_path in enumerate(pages, start=1):
                page_lines = self._extract_texts(engine, page_path)
                if len(pages) > 1:
                    all_text.append(f"--- Halaman {idx} ---")
                all_text.extend(page_lines)
                all_text.append("")

            final_text = "\n".join(all_text).strip()
            self.root.after(0, self._on_ocr_done, final_text, None)
        except Exception as exc:  # noqa: BLE001
            self.root.after(0, self._on_ocr_done, None, exc)

    def _on_ocr_done(self, text, error):
        self.progress.stop()
        if error is not None:
            self.status_var.set("OCR gagal.")
            messagebox.showerror("Terjadi kesalahan saat OCR", str(error))
            return

        self._placeholder_active = False
        self.text_editor.delete("1.0", tk.END)
        self.text_editor.insert(tk.END, text if text else "(Tidak ada teks terdeteksi)")
        self.status_var.set("OCR selesai. Hasil bisa langsung diedit.")

        if self.auto_mode_var.get() and text and text.strip():
            self.status_var.set("OCR selesai. Mode Otomatis aktif -> lanjut ke AI...")
            self.ai_panel.run_full_auto()

    # ------------------------------------------------------------------
    # Aksi: simpan & bersihkan
    # ------------------------------------------------------------------
    def save_text(self):
        content = self.text_editor.get("1.0", tk.END).strip()
        if not content or self._placeholder_active:
            messagebox.showinfo("Kosong", "Tidak ada teks untuk disimpan.")
            return

        path = filedialog.asksaveasfilename(
            title="Simpan sebagai", defaultextension=".txt", filetypes=[("Text file", "*.txt")]
        )
        if not path:
            return

        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

        self.status_var.set(f"Tersimpan: {os.path.basename(path)}")
        messagebox.showinfo("Berhasil", f"Teks berhasil disimpan ke:\n{path}")

    def clear_all(self):
        self.current_image_path = None
        self.current_pdf_pages = []
        self._redraw_dropzone()
        self.text_editor.delete("1.0", tk.END)
        self.text_editor.insert(
            "1.0",
            "Teks hasil OCR akan muncul di sini secara otomatis setelah Anda "
            "upload gambar atau PDF di atas.",
        )
        self._placeholder_active = True
        self.status_var.set("Siap. Klik area di atas untuk upload.")


def main():
    root = tk.Tk()
    app = MainApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
