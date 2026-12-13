@echo off
rem Drag one or more text tabs (.txt) onto this file to make a PDF next to each one.
rem Extra options (tuning, key, ...) need the command line: see text_tab_to_pdf.py.
for %%F in (%*) do "C:\Users\Han Solo\.conda\envs\py312\python.exe" "%~dp0text_tab_to_pdf.py" "%%~F"
pause
