@echo off
rem Bangla Voice Studio for Windows: double-click this file.
rem The first time, it installs what is needed (asking first); after that it opens the studio.
rem Written for Windows 10 and 11. Not yet tried on a real Windows computer: see KNOWN_LIMITATIONS.md.
setlocal
cd /d "%~dp0"
set "SELF=%~f0"
set "HERE=%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
title Bangla Voice Studio
call :find_ffmpeg
if not exist "envs\tools\Scripts\python.exe" goto first
"envs\tools\Scripts\python.exe" scripts\setup.py --check
if not errorlevel 1 goto run
echo.
echo  This copy of Bangla Voice Studio needs to finish or update its setup. It needs internet for this.
echo  What is already downloaded is kept. If this computer has an NVIDIA graphics card, about 3 GB is added so it can be used.
echo.
goto ask

:first

echo.
echo  Bangla Voice Studio: first-time setup
echo  -------------------------------------
echo  This is done once. It installs:
echo    - Python 3.12 and FFmpeg, if this computer does not have them (through winget)
echo    - the program files, about 2 GB, inside this folder (about 3 GB more if there is an NVIDIA graphics card, to use it)
echo    - the BanglaBox voice model, about 3.5 GB
echo  It needs internet now, about 15 GB of free disk and 16 GB of RAM.
echo  After this, the studio works without internet.
echo.

:ask
choice /c YN /m "Start setup"
rem An installed copy still works when its update is declined.
if errorlevel 2 if exist "envs\app\Scripts\python.exe" goto run
if errorlevel 2 exit /b 0

call :find_python
if defined PY goto have_python
call :need_winget || goto fail
echo.
echo Installing Python 3.12...
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
echo Python could not be installed. Install Python 3.12 from https://www.python.org/downloads/ and run this file again.
goto fail

:have_python
where ffmpeg >nul 2>&1 && goto have_ffmpeg
call :need_winget || goto fail
echo.
echo Installing FFmpeg...
winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
call :find_ffmpeg
where ffmpeg >nul 2>&1 && goto have_ffmpeg
echo FFmpeg was installed but cannot be found yet. Close this window and double-click this file again.
goto fail

:have_ffmpeg
echo.
echo Setting up the studio. This takes a while; a stopped download continues when you run this file again.
"%PY%" scripts\setup.py --yes
if errorlevel 1 goto fail
call :shortcut

:run
if exist "envs\app\Scripts\python.exe" goto start
del "envs\.ready" >nul 2>&1
echo Setup is not complete. Double-click this file again to finish it.
goto fail

:start
echo.
echo Starting Bangla Voice Studio. Keep this window open while you use the studio; close it to stop.
"envs\app\Scripts\python.exe" -m bangla_voice studio
if errorlevel 1 goto fail
exit /b 0

:fail
echo.
echo Something went wrong; the lines above say what. Running this file again continues where it stopped.
pause
exit /b 1

rem ---- helpers ----------------------------------------------------------------------------

:find_python
set "PY="
for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%P"
if defined PY exit /b 0
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
exit /b 0

:find_ffmpeg
rem winget does not update the PATH of a window that is already open, so look where it puts FFmpeg.
where ffmpeg >nul 2>&1 && exit /b 0
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%" & exit /b 0
for /f "delims=" %%F in ('dir /b /s "%LOCALAPPDATA%\Microsoft\WinGet\Packages\ffmpeg.exe" 2^>nul') do set "PATH=%%~dpF;%PATH%" & exit /b 0
exit /b 0

:need_winget
where winget >nul 2>&1 && exit /b 0
echo winget is not available. Install "App Installer" from the Microsoft Store, or install
echo Python 3.12 (python.org) and FFmpeg yourself, then run this file again.
exit /b 1

:shortcut
rem A "Bangla Voice Studio" icon on the desktop that starts this file.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Bangla Voice Studio.lnk'); $s.TargetPath = '%SELF%'; $s.WorkingDirectory = '%HERE%'; $s.Save()" >nul 2>&1
exit /b 0
