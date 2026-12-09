@echo off
setlocal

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
    pause & exit /b 1
)

:: Install the build tool from the pinned requirement. requirements.txt pins
:: PyInstaller, so installing "latest" here could build with a version that was
:: never tested. The version actually used is printed for the record.
::
:: Everything below runs through the interpreter as a module (%PY% -m ...).
:: A bare "pyinstaller" call depends on the per-user Scripts folder being on
:: PATH; "pip install --user" does not guarantee that, which is why a machine
:: can report "Requirement already satisfied" and then "pyinstaller is not
:: recognized". Module invocation works either way.
set "PY=py"
%PY% -c "import sys" >nul 2>&1
if %errorlevel% neq 0 set "PY=python"
%PY% -c "import sys" >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: no Python launcher on PATH - tried py and python.
    pause & exit /b 1
)
echo [1/3] Installing dependencies from requirements.txt...
%PY% -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo ERROR: pip install failed.
    pause & exit /b 1
)
%PY% --version
%PY% -m PyInstaller --version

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
:: 1795089600 = 2026-11-19 12:00:00 UTC, this release's fixed build time.
set "SOURCE_DATE_EPOCH=1795089600"
set "PYTHONHASHSEED=0"
%PY% -m PyInstaller --noconfirm --clean --distpath dist\Whereisit-0.1.23 --workpath build\0.1.23 build.spec
if %errorlevel% neq 0 (
    echo ERROR: PyInstaller failed.
    pause & exit /b 1
)

echo.
echo ===========================================
echo  SUCCESS!  EXE is at:  dist\Whereisit-0.1.23\Whereisit.exe
echo ===========================================
echo.
pause
