# Site API 3

Two local tools for turning source material into reviewable text and structured data.

- **Site API** reads an HTML catalog or table, exposes the rows as a local JSON API, and flags changes for human review. A bundled sample works offline with no model.
- **[Audio to Text](audio/README.md)** transcribes recordings on the CPU with a local Whisper model. Its desktop editor can save corrected text, subtitles and timestamped JSON. It runs separately from the web server.

The interface is in Russian. The project targets Windows with Python 3.12. The command-line tools can also run on Linux. This is the first public edition. The sample catalog and contact fields are fictional.

[Инструкция на русском](GUIDE.md) · [Распознавание речи](audio/README.md) · [MIT license](LICENSE)

## Try the catalog

From the project folder with Python 3.12 and Tk installed, run the following in Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Start.cmd
```

On Linux, run `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt` and `.venv/bin/python server.py`. Open [the dashboard](http://127.0.0.1:8765/).

The first launch creates a sample with 40 workshop sessions across six categories. Run the following in a second PowerShell window.

```powershell
$api = 'http://127.0.0.1:8765'
(Invoke-RestMethod "$api/api/sample/items").data | Select-Object -First 3
```

To see a change before accepting it, edit one duration in `examples/catalog.html`, choose **Проверить изменения** and then **Проверить**. Accept or reject the difference. Restore the example file afterwards. Up to five prior snapshots and twenty activity entries per resource stay in the local data folder.

## Transcribe audio

On Windows, run `SetupAudio.cmd` once with internet access to install dependencies and the multilingual small model. Then launch `Audio.cmd` offline. The recording never needs to be placed in this repository. Voice recognition can mishear words and numbers. Review the text against the source before using it.

```powershell
.\.venv\Scripts\python.exe -m audio.recognition "C:\Recordings\example.m4a" --language ru -o "C:\Recordings\example.srt"
```

The output suffix selects TXT, SRT or JSON. The command-line tool refuses to overwrite existing files.

## What stays local

The dashboard binds to 127.0.0.1. Site snapshots and history are plain JSON in `data/`. Other local users and processes may be able to read them. Use only content you have permission to process. Direct HTTPS and optional browser rendering contact the selected public website. Scheduled checks are off by default. The experimental browser mode executes page JavaScript. Use a local HTML file when possible.

Audio recognition reads the recording and model from disk. It does not register transcripts in the web API. Keep recordings, exports, authentication material and model weights out of version control. Installation uses package and model repositories. Individual dependencies and model weights retain their own licenses.

## Development

Run `python -m unittest discover -v` in the configured environment. The tests use synthetic data, temporary directories and a mocked speech engine. Test a real model separately with a recording you can use. There is no cloud API key requirement.

The primary maintainer is [@dgaden11-ops](https://github.com/dgaden11-ops). To report a problem, include the operating system, Python version, steps to reproduce and a small synthetic example. Keep recordings, transcripts and private site data out of issues and pull requests.
