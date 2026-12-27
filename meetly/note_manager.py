"""
Note Manager - accumulates transcript segments and exports meeting notes.

Exports:
  - .txt  : plain timestamped transcript
  - .srt  : SubRip subtitle format
  - .json : structured meeting data
  - .md   : Markdown summary

Key fix: _active stays True until AFTER export_all() completes, so segments
arriving during flush() (background transcription draining) are never dropped.
"""

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Any
import threading

logger = logging.getLogger(__name__)


class NoteManager:

    def __init__(self, config):
        self.config = config
        self._segments: List = []
        self._meeting_meta: Dict[str, Any] = {}
        self._lock = threading.Lock()
        self._active = False          # True while meeting is live OR draining
        self._meeting_dir: Optional[Path] = None

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def start_meeting(self, meta: Dict[str, Any]):
        with self._lock:
            self._segments = []
            self._meeting_meta = meta.copy()
            self._meeting_meta["start_time"] = meta.get("start_time", datetime.now().isoformat())
            self._active = True

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_topic = re.sub(r"[^\w\s-]", "", meta.get("topic", "Meeting")).strip().replace(" ", "_")
            folder_name = f"{ts}_{safe_topic[:40]}"
            self._meeting_dir = Path(self.config.output_dir) / folder_name
            self._meeting_dir.mkdir(parents=True, exist_ok=True)
            logger.info(f"Meeting notes directory: {self._meeting_dir}")

    def end_meeting(self):
        """
        Export all formats then mark session inactive.

        IMPORTANT: _active is set to False only AFTER export_all() so that
        any segments arriving during flush() (background transcription) are
        still accepted and included in the exported files.
        """
        with self._lock:
            if not self._active:
                logger.debug("end_meeting called but no active meeting — skipping.")
                return
            # Record end time but do NOT set _active = False yet
            self._meeting_meta["end_time"] = datetime.now().isoformat()

        # Export with _active still True so late segments can still arrive
        # during the export window (export is fast, flush already completed)
        self.export_all()

        # Now safe to deactivate — flush() has already finished before
        # end_meeting() is called (see tray_app._flush_and_export order)
        with self._lock:
            self._active = False

        logger.info("Meeting notes exported.")

    def add_transcript_segment(self, segment):
        """Accept a TranscriptSegment. Accepts segments as long as _active is True."""
        with self._lock:
            if not self._active:
                logger.debug(f"Dropping late segment (meeting inactive): {segment.text[:40]!r}")
                return
            self._segments.append(segment)

        ts = _ms_to_timestamp(segment.start_ms)
        logger.info(f"[{ts}] {segment.text}")

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def export_all(self):
        if not self._meeting_dir:
            logger.warning("No meeting directory — skipping export.")
            return

        with self._lock:
            segs = list(self._segments)
            meta = dict(self._meeting_meta)

        logger.info(f"Exporting {len(segs)} segments to {self._meeting_dir}")

        base = self._meeting_dir / "transcript"

        if self.config.export_txt:
            self._export_txt(segs, meta, Path(str(base) + ".txt"))
        if self.config.export_srt:
            self._export_srt(segs, Path(str(base) + ".srt"))
        if self.config.export_json:
            self._export_json(segs, meta, Path(str(base) + ".json"))

        self._export_markdown(segs, meta, self._meeting_dir / "summary.md")

    def _export_txt(self, segs, meta, path: Path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"Meeting: {meta.get('topic', 'Unknown')}\n")
            f.write(f"Start:   {meta.get('start_time', '')}\n")
            f.write(f"End:     {meta.get('end_time', '')}\n")
            f.write("=" * 60 + "\n\n")
            for seg in segs:
                if self.config.include_timestamps:
                    f.write(f"[{_ms_to_timestamp(seg.start_ms)}] {seg.text}\n")
                else:
                    f.write(f"{seg.text}\n")
        logger.info(f"TXT export: {path}")

    def _export_srt(self, segs, path: Path):
        with open(path, "w", encoding="utf-8") as f:
            for i, seg in enumerate(segs, start=1):
                f.write(f"{i}\n")
                f.write(f"{_ms_to_srt(seg.start_ms)} --> {_ms_to_srt(seg.end_ms)}\n")
                f.write(f"{seg.text}\n\n")
        logger.info(f"SRT export: {path}")

    def _export_json(self, segs, meta, path: Path):
        data = {
            "meeting": meta,
            "transcript": [
                {
                    "index": i,
                    "start_ms": s.start_ms,
                    "end_ms": s.end_ms,
                    "text": s.text,
                    "confidence": getattr(s, "confidence", 1.0),
                }
                for i, s in enumerate(segs)
            ],
            "word_count": sum(len(s.text.split()) for s in segs),
            "duration_ms": segs[-1].end_ms if segs else 0,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"JSON export: {path}")

    def _export_markdown(self, segs, meta, path: Path):
        start = meta.get("start_time", "")
        end = meta.get("end_time", "")
        duration = _calc_duration(start, end)
        word_count = sum(len(s.text.split()) for s in segs)

        lines = [
            f"# Meeting Notes: {meta.get('topic', 'Teams Meeting')}",
            "",
            f"**Date:** {start[:10] if start else 'Unknown'}  ",
            f"**Duration:** {duration}  ",
            f"**Words transcribed:** {word_count}  ",
            "",
            "---",
            "",
            "## Full Transcript",
            "",
        ]

        for seg in segs:
            ts = f"`{_ms_to_timestamp(seg.start_ms)}`" if self.config.include_timestamps else ""
            lines.append(f"{ts} {seg.text}  ")

        lines += ["", "---", "*Generated by Meetly AI*"]

        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        logger.info(f"Markdown export: {path}")

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def get_live_transcript(self, last_n: int = 20) -> List[str]:
        with self._lock:
            tail = self._segments[-last_n:]
        return [f"[{_ms_to_timestamp(s.start_ms)}] {s.text}" for s in tail]

    @property
    def segment_count(self) -> int:
        with self._lock:
            return len(self._segments)


# ------------------------------------------------------------------
# Formatting helpers
# ------------------------------------------------------------------

def _ms_to_timestamp(ms: int) -> str:
    s, rem = divmod(ms, 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _ms_to_srt(ms: int) -> str:
    s, rem = divmod(ms, 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def _calc_duration(start_iso: str, end_iso: str) -> str:
    try:
        s = datetime.fromisoformat(start_iso)
        e = datetime.fromisoformat(end_iso)
        total_s = int((e - s).total_seconds())
        h, rem = divmod(total_s, 3600)
        m, s = divmod(rem, 60)
        return f"{h}h {m}m {s}s" if h else f"{m}m {s}s"
    except Exception:
        return "Unknown"