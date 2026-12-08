@echo off
REM Builds dist\SCTicketWatch\SCTicketWatch.exe  (run from this folder)
python -m PyInstaller --noconfirm --clean --windowed --name SCTicketWatch --icon assets\icon.ico --add-data "assets;assets" main.py
if errorlevel 1 (
  echo.
  echo BUILD FAILED - see the messages above.
  pause
  exit /b 1
)
echo.
echo BUILD OK:  %CD%\dist\SCTicketWatch\SCTicketWatch.exe
pause
