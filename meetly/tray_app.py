"""
Meetly AI System Tray Application.

Uses pystray for the tray icon and tkinter for the settings/status dialog.
The tray menu provides quick access to: status, current transcript, settings, and quit.
"""

import logging
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from typing import Optional
import queue

logger = logging.getLogger(__name__)

# Try to import pystray; gracefully degrade to console-only mode
try:
    import pystray
    from PIL import Image, ImageDraw
    HAS_TRAY = True
except ImportError:
    HAS_TRAY = False
    logger.warning("pystray/Pillow not installed; running in console-only mode.")


class MeetlyTrayApp:
    """System tray application for Meetly AI."""

    APP_NAME = "Meetly AI"

    def __init__(self, config, teams_monitor, audio_capture, transcription_engine, note_manager):
        self.config = config
        self.teams_monitor = teams_monitor
        self.audio_capture = audio_capture
        self.transcription_engine = transcription_engine
        self.note_manager = note_manager

        self._tray_icon: Optional["pystray.Icon"] = None
        self._root: Optional[tk.Tk] = None
        self._status_window: Optional[tk.Toplevel] = None
        self._settings_window: Optional[tk.Toplevel] = None
        self._running = False
        self._ui_queue: queue.Queue = queue.Queue()

        # Wire transcription callback to UI updates
        _orig = note_manager.add_transcript_segment

        def _patched(seg):
            _orig(seg)
            self._ui_queue.put_nowait(("transcript", seg))

        note_manager.add_transcript_segment = _patched

        transcription_engine.on_model_loaded = lambda backend: self._ui_queue.put_nowait(
            ("model_loaded", backend)
        )
        transcription_engine.on_error = lambda msg: self._ui_queue.put_nowait(("error", msg))
        teams_monitor.on_meeting_start = self._on_meeting_start
        teams_monitor.on_meeting_end = self._on_meeting_end

        self._in_meeting = False
        self._export_thread: Optional[threading.Thread] = None
        self._recording_lock = threading.Lock()  # prevents double-start / double-stop

    # ------------------------------------------------------------------
    # Run / Stop
    # ------------------------------------------------------------------

    def run(self):
        """Start the tray icon and tk event loop."""
        self._running = True
        if HAS_TRAY:
            icon_image = self._make_icon()
            menu = self._build_menu()
            self._tray_icon = pystray.Icon(
                self.APP_NAME,
                icon_image,
                self.APP_NAME,
                menu,
            )
            # Run tray in separate thread, keep main thread for tk
            tray_thread = threading.Thread(
                target=self._tray_icon.run, daemon=True, name="TrayIcon"
            )
            tray_thread.start()
        else:
            logger.info("Tray not available – press Ctrl+C to quit.")

        # Tkinter hidden root (needed for dialogs)
        self._root = tk.Tk()
        self._root.withdraw()
        self._root.title(self.APP_NAME)
        self._root.after(500, self._process_ui_queue)
        self._root.mainloop()

    def stop(self):
        """Shut down tray and tk."""
        self._running = False
        if self._tray_icon:
            self._tray_icon.stop()
        if self._root:
            try:
                self._root.quit()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Tray menu
    # ------------------------------------------------------------------

    def _build_menu(self):
        return pystray.Menu(
            pystray.MenuItem("Status & Transcript", self._open_status_window),
            pystray.MenuItem("Settings", self._open_settings_window),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Recording",
                pystray.Menu(
                    pystray.MenuItem("Start Recording", self._manual_start),
                    pystray.MenuItem("Stop Recording", self._manual_stop),
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit),
        )

    # ------------------------------------------------------------------
    # Meeting event handlers (called from monitor thread)
    # ------------------------------------------------------------------

    def _on_meeting_start(self, meta):
        """Start recording. Guarded by lock — safe to call from multiple sources."""
        with self._recording_lock:
            if self._in_meeting:
                logger.debug("_on_meeting_start ignored — already recording.")
                return
            self._in_meeting = True

        self._ui_queue.put_nowait(("meeting_start", meta))
        self.note_manager.start_meeting(meta)
        self.transcription_engine.start_session()
        self.audio_capture.start()
        logger.info(f"Recording started: {meta.get('topic', '')}")

    def _on_meeting_end(self):
        """Stop recording. Guarded by lock — safe to call from multiple sources."""
        with self._recording_lock:
            if not self._in_meeting:
                logger.debug("_on_meeting_end ignored — not currently recording.")
                return
            self._in_meeting = False

        self._ui_queue.put_nowait(("meeting_end", None))
        # Stop audio immediately — no more chunks will be captured
        self.audio_capture.stop()
        # Run flush + export in a background thread so the tray UI stays
        # responsive while Whisper finishes processing the remaining queue.
        self._export_thread = threading.Thread(
            target=self._flush_and_export, daemon=True, name="FlushExport"
        )
        self._export_thread.start()

    def finish_recording(self):
        """Stop recording if needed and wait until the notes are saved. Used on quit."""
        self._on_meeting_end()
        if self._export_thread and self._export_thread.is_alive():
            logger.info("Saving the meeting notes before closing...")
            self._export_thread.join()

    def _flush_and_export(self):
        """Wait for all queued chunks to transcribe, then export notes."""
        try:
            logger.info("Waiting for transcription queue to drain before export...")
            self.transcription_engine.flush()
            self.note_manager.end_meeting()
            logger.info("Recording stopped and notes exported.")
            self._ui_queue.put_nowait(("export_done", None))
        except Exception as e:
            logger.error(f"Flush/export error: {e}", exc_info=True)

    def _manual_start(self, icon=None, item=None):
        from datetime import datetime
        meta = {"topic": "Manual Recording", "start_time": datetime.now().isoformat()}
        self._on_meeting_start(meta)

    def _manual_stop(self, icon=None, item=None):
        self._on_meeting_end()

    def _quit(self, icon=None, item=None):
        self.stop()

    # ------------------------------------------------------------------
    # UI Queue Processor (runs on tk main thread)
    # ------------------------------------------------------------------

    def _process_ui_queue(self):
        if not self._running:
            return
        while not self._ui_queue.empty():
            try:
                event, data = self._ui_queue.get_nowait()
                self._handle_ui_event(event, data)
            except queue.Empty:
                break
            except Exception as e:
                logger.error(f"UI queue error: {e}")
        if self._root:
            self._root.after(300, self._process_ui_queue)

    def _handle_ui_event(self, event: str, data):
        if event == "transcript" and self._status_window:
            self._append_transcript_line(
                f"[{data.start_ms//1000//60:02d}:{data.start_ms//1000%60:02d}] {data.text}"
            )
        elif event == "model_loaded":
            logger.info(f"Model loaded via {data}")
            self._update_tray_tooltip(f"{self.APP_NAME} — Ready ({data})")
        elif event == "meeting_start":
            self._update_tray_tooltip(f"{self.APP_NAME} — 🔴 Recording")
        elif event == "meeting_end":
            self._update_tray_tooltip(f"{self.APP_NAME} — Finishing transcription...")
        elif event == "export_done":
            self._update_tray_tooltip(f"{self.APP_NAME} — Idle")
        elif event == "error":
            messagebox.showerror(self.APP_NAME, str(data), parent=self._root)

    # ------------------------------------------------------------------
    # Status Window
    # ------------------------------------------------------------------

    def _open_status_window(self, icon=None, item=None):
        if self._status_window and self._status_window.winfo_exists():
            self._status_window.lift()
            return

        win = tk.Toplevel(self._root)
        win.title(f"{self.APP_NAME} — Live Transcript")
        win.geometry("640x480")
        self._status_window = win

        frame = ttk.Frame(win, padding=8)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="Live Transcript", font=("Segoe UI", 12, "bold")).pack(anchor="w")

        self._transcript_text = tk.Text(frame, wrap=tk.WORD, font=("Consolas", 10), state=tk.DISABLED)
        scrollbar = ttk.Scrollbar(frame, command=self._transcript_text.yview)
        self._transcript_text.configure(yscrollcommand=scrollbar.set)
        self._transcript_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Status bar
        status_frame = ttk.Frame(win, padding=(8, 4))
        status_frame.pack(fill=tk.X)
        self._status_label = ttk.Label(
            status_frame,
            text=self._get_status_text(),
            font=("Segoe UI", 9),
        )
        self._status_label.pack(side=tk.LEFT)

        ttk.Button(status_frame, text="Open Output Folder", command=self._open_output_dir).pack(side=tk.RIGHT)

        # Populate with existing transcript lines
        for line in self.note_manager.get_live_transcript(50):
            self._append_transcript_line(line)

    def _append_transcript_line(self, line: str):
        if not (self._status_window and hasattr(self, "_transcript_text")):
            return
        try:
            self._transcript_text.configure(state=tk.NORMAL)
            self._transcript_text.insert(tk.END, line + "\n")
            self._transcript_text.see(tk.END)
            self._transcript_text.configure(state=tk.DISABLED)
        except Exception:
            pass

    def _get_status_text(self) -> str:
        parts = []
        parts.append(f"Backend: {self.transcription_engine.backend or 'Loading...'}")
        parts.append("🔴 Recording" if self._in_meeting else "⚪ Idle")
        parts.append(f"Teams: {'Running' if self.teams_monitor.is_teams_running else 'Not detected'}")
        return "  |  ".join(parts)

    # ------------------------------------------------------------------
    # Settings Window
    # ------------------------------------------------------------------

    def _open_settings_window(self, icon=None, item=None):
        if self._settings_window and self._settings_window.winfo_exists():
            self._settings_window.lift()
            return

        win = tk.Toplevel(self._root)
        win.title(f"{self.APP_NAME} — Settings")
        win.geometry("480x520")
        win.resizable(False, False)
        self._settings_window = win

        nb = ttk.Notebook(win)
        nb.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # --- Model tab ---
        model_frame = ttk.Frame(nb, padding=12)
        nb.add(model_frame, text="Model")

        ttk.Label(model_frame, text="Whisper Model:").grid(row=0, column=0, sticky="w", pady=4)
        self._model_var = tk.StringVar(value=self.config.whisper_model)
        model_combo = ttk.Combobox(
            model_frame, textvariable=self._model_var,
            values=["small", "medium", "large-v3"], state="readonly", width=15
        )
        model_combo.grid(row=0, column=1, sticky="w", pady=4)

        self._gpu_var = tk.BooleanVar(value=self.config.use_gpu)
        ttk.Checkbutton(model_frame, text="Use NVIDIA GPU", variable=self._gpu_var).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=4
        )

        ttk.Label(model_frame, text="Language (ISO code):").grid(row=2, column=0, sticky="w", pady=4)
        self._lang_var = tk.StringVar(value=self.config.whisper_language)
        lang_frame = ttk.Frame(model_frame)
        lang_frame.grid(row=2, column=1, sticky="w")
        lang_entry = ttk.Entry(lang_frame, textvariable=self._lang_var, width=8)
        lang_entry.pack(side=tk.LEFT)
        # Predefined shortcut buttons for common choices
        ttk.Button(lang_frame, text="sq (Albanian)", width=14,
                   command=lambda: self._lang_var.set("sq")).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(lang_frame, text="auto", width=5,
                   command=lambda: self._lang_var.set("auto")).pack(side=tk.LEFT, padx=(2, 0))
        ttk.Label(model_frame, text="⚠  For Albanian meetings, keep this set to 'sq'",
                  foreground="#b05000", font=("Segoe UI", 8)).grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )

        ttk.Label(model_frame, text="CPU Threads:").grid(row=4, column=0, sticky="w", pady=4)
        self._threads_var = tk.IntVar(value=self.config.whisper_threads)
        ttk.Spinbox(model_frame, from_=1, to=16, textvariable=self._threads_var, width=5).grid(
            row=4, column=1, sticky="w"
        )

        # --- Audio tab ---
        audio_frame = ttk.Frame(nb, padding=12)
        nb.add(audio_frame, text="Audio")

        ttk.Label(audio_frame, text="Audio Device:").grid(row=0, column=0, sticky="w", pady=4)
        self._device_var = tk.StringVar(value=self.config.audio_device)
        device_entry = ttk.Entry(audio_frame, textvariable=self._device_var, width=38)
        device_entry.grid(row=0, column=1, sticky="w", pady=4)

        ttk.Label(audio_frame, text="Longest piece (s):").grid(row=1, column=0, sticky="w", pady=4)
        self._max_piece_var = tk.DoubleVar(value=self.config.max_piece_seconds)
        ttk.Spinbox(audio_frame, from_=8.0, to=30.0, increment=1.0, textvariable=self._max_piece_var, width=6).grid(
            row=1, column=1, sticky="w"
        )

        # --- Output tab ---
        output_frame = ttk.Frame(nb, padding=12)
        nb.add(output_frame, text="Output")

        ttk.Label(output_frame, text="Output Directory:").grid(row=0, column=0, sticky="w", pady=4)
        self._output_dir_var = tk.StringVar(value=self.config.output_dir)
        ttk.Entry(output_frame, textvariable=self._output_dir_var, width=30).grid(row=0, column=1, sticky="w")
        ttk.Button(output_frame, text="Browse…", command=self._browse_output_dir).grid(row=0, column=2, padx=4)

        self._export_txt_var = tk.BooleanVar(value=self.config.export_txt)
        self._export_srt_var = tk.BooleanVar(value=self.config.export_srt)
        self._export_json_var = tk.BooleanVar(value=self.config.export_json)
        ttk.Checkbutton(output_frame, text="Export TXT", variable=self._export_txt_var).grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(output_frame, text="Export SRT (subtitles)", variable=self._export_srt_var).grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(output_frame, text="Export JSON", variable=self._export_json_var).grid(row=3, column=0, columnspan=2, sticky="w")

        # --- Auto-start tab ---
        autostart_frame = ttk.Frame(nb, padding=12)
        nb.add(autostart_frame, text="Auto-Start")

        self._autostart_var = tk.BooleanVar(value=self.config.auto_start_with_teams)
        ttk.Checkbutton(
            autostart_frame,
            text="Auto-start recording when Teams meeting is detected",
            variable=self._autostart_var,
        ).pack(anchor="w", pady=4)

        ttk.Button(
            autostart_frame,
            text="Register Windows Auto-Start (Task Scheduler)",
            command=self._register_autostart,
        ).pack(anchor="w", pady=8)

        # Save / Cancel
        btn_frame = ttk.Frame(win)
        btn_frame.pack(fill=tk.X, padx=8, pady=8)
        ttk.Button(btn_frame, text="Save", command=self._save_settings).pack(side=tk.RIGHT, padx=4)
        ttk.Button(btn_frame, text="Cancel", command=win.destroy).pack(side=tk.RIGHT)

    def _browse_output_dir(self):
        d = filedialog.askdirectory(initialdir=self.config.output_dir)
        if d:
            self._output_dir_var.set(d)

    def _save_settings(self):
        self.config.whisper_model = self._model_var.get()
        self.config.use_gpu = self._gpu_var.get()
        self.config.whisper_language = self._lang_var.get()
        self.config.whisper_threads = self._threads_var.get()
        self.config.audio_device = self._device_var.get()
        self.config.max_piece_seconds = self._max_piece_var.get()
        self.config.output_dir = self._output_dir_var.get()
        self.config.export_txt = self._export_txt_var.get()
        self.config.export_srt = self._export_srt_var.get()
        self.config.export_json = self._export_json_var.get()
        self.config.auto_start_with_teams = self._autostart_var.get()
        self.config.save()
        messagebox.showinfo(self.APP_NAME, "Settings saved. Restart Meetly AI for model changes to take effect.")
        if self._settings_window:
            self._settings_window.destroy()

    def _register_autostart(self):
        """Register Meetly AI in Windows Task Scheduler to run at login."""
        try:
            from meetly.autostart import register_task_scheduler
            register_task_scheduler()
            messagebox.showinfo(self.APP_NAME, "Meetly AI registered to auto-start with Windows.")
        except Exception as e:
            messagebox.showerror(self.APP_NAME, f"Auto-start registration failed:\n{e}")

    def _open_output_dir(self):
        import os, subprocess
        output = self.config.output_dir
        if os.path.isdir(output):
            subprocess.Popen(f'explorer "{output}"')

    def _update_tray_tooltip(self, text: str):
        if self._tray_icon:
            self._tray_icon.title = text

    # ------------------------------------------------------------------
    # Icon generation
    # ------------------------------------------------------------------

    @staticmethod
    def _make_icon(size: int = 64) -> "Image.Image":
        """Generate a simple blue microphone icon."""
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Background circle
        draw.ellipse([0, 0, size - 1, size - 1], fill=(30, 120, 220, 255))

        # Microphone body
        cx, cy = size // 2, size // 2
        mic_w, mic_h = size // 5, size // 3
        draw.rounded_rectangle(
            [cx - mic_w, cy - mic_h, cx + mic_w, cy + mic_h // 3],
            radius=mic_w,
            fill=(255, 255, 255, 230),
        )

        # Stand
        draw.arc(
            [cx - mic_w - 4, cy - mic_h // 4, cx + mic_w + 4, cy + mic_h * 2 // 3 + 4],
            start=0, end=180,
            fill=(255, 255, 255, 200),
            width=3,
        )
        stand_x = cx
        draw.line([(stand_x, cy + mic_h * 2 // 3 + 4), (stand_x, cy + mic_h * 2 // 3 + 10)],
                  fill=(255, 255, 255, 200), width=3)
        draw.line([(stand_x - 8, cy + mic_h * 2 // 3 + 10), (stand_x + 8, cy + mic_h * 2 // 3 + 10)],
                  fill=(255, 255, 255, 200), width=3)

        return img