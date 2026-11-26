@echo off
rem Start GhostLink.bat - double-click it to open the GhostLink Lite window.
rem It only starts the Python program pc\ghostlink_app.py.
rem Double-click to open the GhostLink Lite app
rem %~dp0 = the folder where this .bat file is, so it works from anywhere.
rem pythonw = Python without a black console window.
rem start "" = run it as a separate program and close this batch file.
rem The empty "" is the window title that the start command requires when
rem the path is quoted.
start "" pythonw "%~dp0pc\ghostlink_app.py"
