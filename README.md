# Speed Reader

A Windows 11 app that shows an article one word at a time, in the same place, at 60 to 1000 words a minute.

![The app window](docs/screenshot.png)

It takes web links, pasted text, and PDF or Word (.docx) files that you open or drag onto the window, and keeps the main story without the adverts and other headlines.

## Start it

1. On this page, press the green **Code** button, then **Download ZIP**.
2. Right-click the zip and choose **Extract All**.
3. Open the new folder and double-click **Start Speed Reader.bat**. The first run takes a minute or two.

If it says Python is missing, open Terminal, run `winget install Python.Python.3.13`, then double-click the file again.

Keys, switches and what it can't read are in [README.txt](README.txt). First edit. Second edit.

## What each file does

| File | What it does |
| --- | --- |
| `Start Speed Reader.bat` | Starts the app, and sets it up the first time |
| `speed_reader.py` | The window, buttons, keys and settings |
| `extract.py` | Pulls the main story out of web pages, PDFs and Word files |
| `pacing.py` | Works out how long each word stays up |
| `requirements.txt` | The add-ons the app downloads on first run |

## Status

Version 2, 26 December 2026: adds Stop, New, and drag and drop anywhere on the window. The automatic checks run on Linux, so drag and drop still needs a try on Windows.
