"""Convert a local audio stream to timestamped text using a preinstalled model."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_MODEL = Path(__file__).resolve().parent.parent / "models" / "small"
FORMATS = ("txt", "srt", "json")
LANGUAGES = {"Русский": "ru", "Авто": None, "Английский": "en"}
MEDIA = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".webm", ".mp4", ".aac"}


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def timestamp(seconds: float) -> str:
    whole, ms = divmod(max(0, round(1000 * seconds)), 1000)
    hours, within_hour = divmod(whole, 3600)
    minutes, sec = divmod(within_hour, 60)
    return f"{hours:02}:{minutes:02}:{sec:02},{ms:03}"


def render(cues: list[Cue], fmt: str) -> str:
    if fmt == "txt":
        return "\n".join(c.text for c in cues) + "\n"
    if fmt == "json":
        return json.dumps([asdict(c) for c in cues], ensure_ascii=False, indent=2) + "\n"
    if fmt == "srt":
        return (
            "\n\n".join(
                f"{i}\n{timestamp(c.start)} --> {timestamp(c.end)}\n{c.text}"
                for i, c in enumerate(cues, 1)
            )
            + "\n"
        )
    raise ValueError("Формат должен быть TXT, SRT или JSON.")


def check_model(folder: Path) -> None:
    needed = ("model.bin", "tokenizer.json", "config.json")
    if not all((folder / name).is_file() for name in needed):
        raise ValueError(
            "Нет полной модели. Выполните SetupAudio.cmd или укажите папку модели faster-whisper."
        )


def recognize(
    source: Path,
    folder: Path,
    language: str | None = "ru",
    on_progress: Callable[[int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[Cue]:
    if not source.is_file() or source.suffix.lower() not in MEDIA:
        raise ValueError("Выберите локальную аудиозапись в поддерживаемом формате.")
    if not source.stat().st_size:
        raise ValueError("Запись пуста.")
    check_model(folder)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Установите зависимости из audio/requirements.txt.") from exc

    def checkpoint():
        if cancelled is not None and cancelled():
            raise InterruptedError("Расшифровка остановлена.")

    checkpoint()
    model = WhisperModel(
        str(folder.resolve()), device="cpu", compute_type="int8", local_files_only=True
    )
    checkpoint()
    cues = []
    with source.open("rb") as stream:
        segments, meta = model.transcribe(
            stream,
            language=language,
            task="transcribe",
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        for segment in segments:
            checkpoint()
            text = " ".join(segment.text.split())
            if text:
                start = max(0.0, float(segment.start))
                cues.append(Cue(start, max(float(segment.end), start + 0.001), text))
            if on_progress and meta.duration > 0:
                on_progress(min(99, round(100 * segment.end / meta.duration)))
    checkpoint()
    if not cues:
        raise ValueError("Речь не обнаружена. Проверьте запись и выбранный язык.")
    if on_progress:
        on_progress(100)
    return cues


def main(argv=None):
    cli = argparse.ArgumentParser(description="Локальная расшифровка речи на процессоре.")
    cli.add_argument("audio", type=Path)
    cli.add_argument(
        "--model", type=Path, default=DEFAULT_MODEL, help="Папка локальной модели CTranslate2"
    )
    cli.add_argument("--language", choices=("ru", "en", "auto"), default="ru")
    cli.add_argument(
        "--output", "-o", type=Path, required=True, help="Новый файл .txt, .srt или .json"
    )
    args = cli.parse_args(argv)
    fmt = args.output.suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        cli.error("Выберите расширение .txt, .srt или .json.")
    try:
        if args.output.exists():
            raise FileExistsError("Файл уже существует. Задайте другое имя.")
        cues = recognize(
            args.audio, args.model, None if args.language == "auto" else args.language
        )
        with args.output.open("x", encoding="utf-8") as file:
            file.write(render(cues, fmt))
        print(f"Готово. Фрагментов речи — {len(cues)}.")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Ошибка. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
