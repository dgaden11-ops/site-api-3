"""Tests for local-only model selection, editing, export and error handling."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from audio.desktop import edited
from audio.recognition import Cue, main, recognize, render, timestamp


class SpeechTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name in ("model.bin", "config.json", "tokenizer.json", "clip.wav"):
            (self.folder / name).write_bytes(b"fixture")
        self.record = self.folder / "clip.wav"
        self.lines = [Cue(0, 1.5, "Первая фраза."), Cue(1.5, 2.9, "Вторая фраза.")]
        self.factory = Mock()
        self.factory.return_value.transcribe.return_value = (
            iter(self.lines),
            SimpleNamespace(duration=3),
        )
        mod = patch.dict(
            sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=self.factory)}
        )
        mod.start()
        self.addCleanup(mod.stop)

    def test_clock(self):
        self.assertEqual(timestamp(3599.9998), "01:00:00,000")
        self.assertEqual(timestamp(0.003), "00:00:00,003")

    def test_local_only(self):
        updates = []
        self.assertEqual(
            recognize(self.record, self.folder, on_progress=updates.append), self.lines
        )
        self.factory.assert_called_once_with(
            str(self.folder.resolve()), device="cpu", compute_type="int8", local_files_only=True
        )
        opts = self.factory.return_value.transcribe.call_args.kwargs
        self.assertEqual(opts["language"], "ru")
        self.assertEqual(opts["task"], "transcribe")
        self.assertEqual(updates[-1], 100)

    def test_missing_tokenizer(self):
        (self.folder / "tokenizer.json").unlink()
        with self.assertRaises(ValueError):
            recognize(self.record, self.folder)
        self.factory.assert_not_called()

    def test_cancel(self):
        with self.assertRaises(InterruptedError):
            recognize(self.record, self.folder, cancelled=lambda: True)
        self.factory.assert_not_called()

    def test_silence(self):
        self.factory.return_value.transcribe.return_value = (
            iter(()),
            SimpleNamespace(duration=3),
        )
        with self.assertRaisesRegex(ValueError, "Речь"):
            recognize(self.record, self.folder)

    def test_editor(self):
        text = "Исправлено\nГотово"
        self.assertIn("00:00:01,500 --> 00:00:02,900\nГотово", edited(self.lines, text, "srt"))
        self.assertEqual(json.loads(edited(self.lines, text, "json"))[0]["text"], "Исправлено")
        self.assertEqual(edited(self.lines, "Один абзац", "txt"), "Один абзац\n")
        with self.assertRaises(ValueError):
            edited(self.lines, "Один абзац", "srt")

    def test_plain(self):
        self.assertEqual(render(self.lines, "txt"), "Первая фраза.\nВторая фраза.\n")
        with self.assertRaises(ValueError):
            render(self.lines, "exe")

    def test_cli_protects_output(self):
        out = self.folder / "result.txt"
        args = [str(self.record), "--model", str(self.folder), "--output", str(out)]
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(main(args), 0)
            self.assertEqual(out.read_text(encoding="utf-8"), render(self.lines, "txt"))
            out.write_text("keep", encoding="utf-8")
            self.assertEqual(main(args), 1)
            self.assertEqual(out.read_text(encoding="utf-8"), "keep")

    def test_input(self):
        self.record.write_bytes(b"")
        with self.assertRaises(ValueError):
            recognize(self.record, self.folder)
        with self.assertRaises(ValueError):
            recognize(self.folder / "missing.wav", self.folder)
        self.factory.assert_not_called()
