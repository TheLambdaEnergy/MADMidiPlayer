@echo off
rem MIDI visualizer launcher. Double-click to start the GUI (no console window).
rem NOTE: keep this file pure ASCII. cmd.exe reads .cmd in the OEM codepage,
rem so UTF-8 Chinese comments would be mangled into broken commands.
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo Virtual environment not found.
    echo Run this first:  C:\Python314\python.exe -m venv .venv
    echo Then:            .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" -m midivis
exit /b 0
