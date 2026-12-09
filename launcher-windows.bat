@echo off
rem a wrapper for windows users to easily run the python script just by double clicking this bat file

rem it first tries to run launcher.py with system installed python 3.8+.
rem if python 3.8+ is not installed on the system, it downloads and uses a portable version from the official python.org site.
rem (the Windows firewall is handled by launcher.py itself: it asks for admin rights only to let the TV in to its port, and removes the rule again when it exits, see lib\firewall.py)

cd /d "%~dp0"

rem do we have python3.8+ on the system? If yes, let's use that one
for %%P in (python py) do (
    %%P -c "import sys; sys.exit(sys.version_info < (3, 8))" 2>nul && (
        %%P launcher.py %*
        goto end
    )
)

rem otherwise download a portable python to the "python" folder next to the script, which the user can delete after the use by deleting the entire manifestbro folder. Becaue we don't want to install additional stuff to the users computer if we don't need to.
if not exist python\python.exe (
    echo Python 3.8+ not found. Downloading portable Python from python.org...
    curl -fL -o python.zip https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip || goto failed
    powershell -NoProfile -Command "Expand-Archive -Force python.zip python" || goto failed
    del python.zip

    rem this should not be needed (because we should trust the official python.org site), but we can check that the python.exe is signed by the Python Software Foundation to prevent supply chain attacks (and it is just a single line of code to check that)
    powershell -NoProfile -Command "$sig = Get-AuthenticodeSignature python\python.exe; if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notlike '*Python Software Foundation*') { exit 1 }" || (
        rmdir /s /q python
        goto failed
    )
)
python\python.exe launcher.py %*
goto end

:failed
echo Failed to download or verify portable Python.

:end
pause
