@echo off
setlocal
cd /d "%~dp0" || exit /b 1

echo ===========================================
echo  Whereisit -- EXE Build Script
echo ===========================================
echo.

:: The app icon comes from assets\icon.ico: PyInstaller embeds it into the EXE
:: (build.spec, icon=) and the app loads the same file at runtime for the window
:: and taskbar icon. Fail loudly rather than produce an EXE without it.
if not exist assets\icon.ico (
    echo ERROR: assets\icon.ico not found.
    echo        The EXE icon and the window icon are built from that file.
    exit /b 1
)

:: Build in a dedicated environment so installation never changes global packages.
set "PY=python"
%PY% -c "import sys" >nul 2>&1
if errorlevel 1 set "PY=py -3.13"
echo [1/3] Preparing the isolated build environment...
%PY% -m venv build\venv
if errorlevel 1 exit /b 1
set "PY=build\venv\Scripts\python.exe"
%PY% -m pip install -r requirements.txt -r requirements-build.lock
if errorlevel 1 exit /b 1
%PY% --version
%PY% -m PyInstaller --version
if errorlevel 1 exit /b 1

:: Keep earlier build artefacts; PyInstaller uses a dedicated work directory.
echo.
echo [2/3] Preparing release build...

:: Build the EXE
echo.
echo [3/3] Building EXE...
:: Reproducible build. PyInstaller stamps the current time into the executable's
:: PE header, so two builds from the same source normally differ byte-for-byte.
:: A fixed timestamp (SOURCE_DATE_EPOCH, per reproducible-builds.org) and
:: disabled hash randomisation make the output reproducible: a rebuild of this
:: revision on this toolchain yields the same executable.
::
:: Bump this value to the release date when the revision changes, then rebuild,
:: re-record the artefact hash and re-run the suites.
:: 1797854400 = 2026-12-21 12:00:00 UTC, this release's fixed build time.
set "SOURCE_DATE_EPOCH=1797854400"
set "PYTHONHASHSEED=0"
%PY% -m PyInstaller --noconfirm --clean --distpath dist\Whereisit-0.1.24 --workpath build\0.1.24 build.spec
if %errorlevel% neq 0 (
    echo ERROR: PyInstaller failed.
    exit /b 1
)

echo.
echo ===========================================
echo  SUCCESS!  EXE is at:  dist\Whereisit-0.1.24\Whereisit.exe
echo ===========================================
echo.
exit /b 0
