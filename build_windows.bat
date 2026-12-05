@echo off
REM Builds KMPharmaDesk.exe  (run this once on a Windows PC that has Python 3.10+).
cd /d "%~dp0"
python -m venv .venv
call .venv\Scripts\activate.bat
pip install -r requirements.txt || goto :fail
python -m pytest -q tests || goto :fail
pyinstaller --noconfirm --clean --windowed --name KMPharmaDesk ^
  --hidden-import dbfread --hidden-import xlrd --hidden-import openpyxl ^
  main.py || goto :fail
echo.
echo Done. Your program is in:  dist\KMPharmaDesk\KMPharmaDesk.exe
echo Copy the whole "KMPharmaDesk" folder to the office PC and make a desktop shortcut to the .exe.
pause
exit /b 0
:fail
echo.
echo Something went wrong - see the messages above.
pause
exit /b 1
