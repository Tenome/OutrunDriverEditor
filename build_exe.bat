@echo off
rem Makes dist\DriverStudio.exe. Needs: pip install pyinstaller, and plugin\build_plugin.bat run first
cd /d "%~dp0"
python -m PyInstaller --onefile --runtime-tmpdir . --windowed --noconfirm --name DriverStudio --paths tools --add-data "%~dp0tools/*.py;tools" --add-data "%~dp0plugin/build/dsound.dll;plugin/build" --specpath build tools\driver_studio.py
