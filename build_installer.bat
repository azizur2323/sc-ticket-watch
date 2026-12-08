@echo off
REM Creates installer_output\SCTicketWatch_Setup.exe  (needs the free Inno Setup 6 + build_exe.bat run first)
if not exist dist\SCTicketWatch\SCTicketWatch.exe (
  echo Run build_exe.bat first - dist\SCTicketWatch\SCTicketWatch.exe was not found.
  pause
  exit /b 1
)
set ISCC=
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if "%ISCC%"=="" (
  echo Inno Setup 6 is not installed. Download it free from https://jrsoftware.org/isdl.php
  pause
  exit /b 1
)
"%ISCC%" installer.iss
if errorlevel 1 ( echo INSTALLER BUILD FAILED & pause & exit /b 1 )
echo.
echo DONE: %CD%\installer_output\SCTicketWatch_Setup.exe
pause
