"""Explicit online installation, separate from recognition. Never reads recordings."""

import argparse
import os
from pathlib import Path

from .recognition import DEFAULT_MODEL, check_model


def main():
    cli = argparse.ArgumentParser(description="Загрузка модели распознавания из Hugging Face")
    cli.add_argument("--size", choices=("tiny", "base", "small", "medium"), default="small")
    cli.add_argument("--folder", type=Path)
    opts = cli.parse_args()
    target = opts.folder or DEFAULT_MODEL.parent / opts.size
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    from faster_whisper.utils import download_model

    print("Установка модели", opts.size, "в", target, flush=True)
    download_model(opts.size, output_dir=str(target))
    check_model(target)
    print("Готово. Для распознавания сеть не требуется.")


if __name__ == "__main__":
    main()
