## this Client dataclass holds everything we know about the computer which runs launcher.py (the TV side is lib/tv.py)
## very useful for bug reports
##
## usage: from lib.client import check_client -> client = check_client(), print(client)

import ctypes, dataclasses, os, platform, shlex, shutil, sys

## the linux distro describes itself here (PRETTY_NAME line), almost every distro has it, termux and some embedded systems don't
OS_RELEASE_PATH = "/etc/os-release"


## everything we know about the computer we run on
@dataclasses.dataclass
class Client:
    os: str                ## OS, its version and CPU, like "Ubuntu 24.04.1 LTS (x86_64)", "Windows 11 (AMD64)" or "macOS 15.1 (arm64)"
    python: str            ## python version, like "3.14.0"
    ssh: bool = False      ## are the ssh and ssh-keygen commands on PATH (devmode needs both)
    admin: bool = False    ## do we run elevated (admin on windows, root elsewhere)
    termux: bool = False   ## do we run inside the termux app on android

    ## how we show the computer in reports, like "Ubuntu 24.04.1 LTS (x86_64), python 3.14.0, ssh installed, admin"
    ## ssh is always shown (missing ssh is the interesting bit in a bug report), admin and termux only when true
    def __str__(self):
        details = [self.os, f"python {self.python}", "ssh installed" if self.ssh else "ssh missing"]
        details += [flag for flag in ("admin", "termux") if getattr(self, flag)]
        return ", ".join(details)

## one human string for the OS, like "Ubuntu 24.04.1 LTS (x86_64)", "Windows 11 (AMD64)" or "macOS 15.1 (arm64)"
## users know their macOS version and linux distro, not their kernel version, so the kernel is only the fallback (like "Linux 6.8.0 (aarch64)" on termux)
def os_name():
    system, release = platform.system(), platform.release()
    mac_version = platform.mac_ver()[0]                       ## like "15.1" on a mac, "" everywhere else
    distro = linux_distro() if system == "Linux" else None    ## like "Ubuntu 24.04.1 LTS", None if we don't know
    if mac_version:
        name = f"macOS {mac_version}"   ## instead of "Darwin 23.1.0"
    elif distro:
        name = distro                   ## instead of "Linux 6.8.0-48-generic"
    else:                               ## platform returns "" for the parts it can't find out, so we skip those
        name = " ".join(part for part in (system, release) if part) or "unknown OS"
    machine = platform.machine()
    return f"{name} ({machine})" if machine else name

## the linux distro name, like "Ubuntu 24.04.1 LTS", from the PRETTY_NAME="..." line of /etc/os-release
## returns None if there is no such file / line, or it's empty (platform.freedesktop_os_release() does the same, but only since python 3.10)
def linux_distro():
    try:
        with open(OS_RELEASE_PATH, encoding="utf-8") as file:
            for line in file:
                if line.startswith("PRETTY_NAME="):
                    ## the value is quoted like in a shell script, shlex removes the quotes the same way a shell would
                    return " ".join(shlex.split(line[len("PRETTY_NAME="):])).strip() or None
    except (OSError, ValueError):  ## no file / not utf-8 / broken quotes, only for display, never mind
        pass
    return None

## does this process run as admin (windows) / root (everything else)?
def is_admin():
    if os.name == "nt":  ## windows doesn't have os.geteuid
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid() == 0

## find out what we can about this computer (like check_tv, but everything is local, so no thread pool is needed)
## only the facts, devmode.is_ssh_available(client) is the one which tells the user how to install ssh
def check_client():
    return Client(os=os_name(), python=platform.python_version(),
                  ssh=all(shutil.which(command) for command in ("ssh", "ssh-keygen")),
                  admin=is_admin(), termux="com.termux" in sys.prefix)  ## same termux detection as devmode.py
