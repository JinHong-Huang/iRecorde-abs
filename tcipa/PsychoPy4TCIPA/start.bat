@echo off
setlocal DisableDelayedExpansion

pushd "%~dp0" || exit /b 1
if not defined TCIPA_PYTHON if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" (
    set "TCIPA_PYTHON=%VIRTUAL_ENV%\Scripts\python.exe"
)
if not defined TCIPA_PYTHON if exist ".venv-psychopy\Scripts\python.exe" (
    set "TCIPA_PYTHON=.venv-psychopy\Scripts\python.exe"
)
if not defined TCIPA_PYTHON set "TCIPA_PYTHON=.venv-psychopy-win\Scripts\python.exe"

if not exist "%TCIPA_PYTHON%" (
    >&2 echo Windows Python environment missing: %TCIPA_PYTHON%
    >&2 echo Set TCIPA_PYTHON to an existing Windows Python environment, or see README.md.
    popd
    exit /b 1
)

"%TCIPA_PYTHON%" main.py %*
set "TCIPA_EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %TCIPA_EXIT_CODE%
