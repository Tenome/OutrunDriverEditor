@echo off
rem Makes dist\DriverStudio.exe. Needs: pip install pyinstaller
cd /d "%~dp0"
python -m PyInstaller --onefile --windowed --noconfirm --name DriverStudio --paths tools --add-data "%~dp0tools/*.py;tools" --specpath build tools\driver_studio.py
