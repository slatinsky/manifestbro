## this TV dataclass holds everything we know about one TV
## the advantage is that we need to only pass this tv object to other functions without "prop drilling" (idk if that term exists in python3)
##
## usage:
## (import the names, like "from lib.tv import check_tv", because "tv" is the name of our TV variables)

import concurrent.futures, dataclasses, os, re, socket, urllib.request
import xml.etree.ElementTree as ET

from . import ssap
from .devmode import fetch_locked_key  ## by name, because check_tv has a "devmode" variable which would hide the module
from .errors import LauncherError

## we save the keys next to launcher.py (the folder above this lib folder)
KEY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


## the user didn't pick a TV (CTRL+C or CTRL+D at the prompt)
class TVError(LauncherError):
    pass


## everything we know about one TV
@dataclasses.dataclass
class TV:
    ip: str
    name: str = "unknown TV"
    webos: str = None         ## webOS version, like "11.2.0"
    firmware: str = None      ## firmware version, like "43.22.38"
    region: str = None        ## hardware region the TV was made for, like "US"
    country: str = None       ## country set by the user, like "USA"
    service_country: str = None  ## LG Services Country set by the user, like "USA"
    ssh: bool = False         ## is port 22 open
    telnet: bool = False      ## is port 23 open
    devmode: bool = False     ## is port 9922 open
    keyserver: bool = False   ## is port 9991 open and locked rsa key available?
    locked_key: bytes = dataclasses.field(default=None, repr=False)  ## locker rsa key from the key server, unlocks with the passphrase from the devmode app (repr=False so debug prints don't print it)

    ## keys we save next to launcher.py, so the user has to pair only the first time (with IP in the name, in case the user has multiple TVs)
    @property
    def devmode_key_path(self):  ## unlocked devmode SSH key for "ssh -i"
        return os.path.join(KEY_DIR, f"{self.ip}_devmode.key")

    @property
    def ssap_key_path(self):     ## SSAP client key, so the TV doesn't show the pairing prompt again
        return os.path.join(KEY_DIR, f"{self.ip}_ssap.key")

    ## how we show the TV to the user, like "[LG] webOS TV OLED55G6WUA (192.168.77.22, webOS 11.2.0, devmode, keyserver)"
    def __str__(self):
        details = [self.ip]
        if self.webos:
            details.append(f"webOS {self.webos}")
        if self.firmware:
            details.append(f"firmware {self.firmware}")
        details += [flag for flag in ("ssh", "telnet", "devmode", "keyserver") if getattr(self, flag)]
        return f"{self.name} ({', '.join(details)})"

## tell the user a friendly name of the TVs to tell which is which (from UPnP description)
def tv_name(description_url):
    try:
        with urllib.request.urlopen(description_url, timeout=3) as response:
            return ET.fromstring(response.read()).findtext(".//{*}friendlyName") or "unknown TV"
    except Exception:
        return "unknown TV"  ## only for display, never mind

## fetch webos version using SSAP hello (which doesn't require pairing prompt)
## works even on webOS 1.4.0
def tv_version(ip):
    try:
        with ssap.WebSocket(ip, timeout=4) as ws:
            return ssap.hello(ws, timeout=4)
    except Exception:
        return None  ## it will fail if the TV is in "Active Standby"


## does the TV accept connections on this TCP port?
def port_open(ip, port):
    try:
        socket.create_connection((ip, port), timeout=2).close()
        return True
    except OSError:
        return False

## find out what we can about the TV without pairing
def check_tv(ip, description_url=None):
    ## run all the checks at the same time so save some miliseconds of waiting
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        name = pool.submit(tv_name, description_url)
        webos = pool.submit(tv_version, ip)
        ssh = pool.submit(port_open, ip, 22)
        telnet = pool.submit(port_open, ip, 23)
        devmode = pool.submit(port_open, ip, 9922)
        locked_key = pool.submit(fetch_locked_key, ip)
    return TV(ip=ip, name=name.result(), webos=webos.result(), ssh=ssh.result(), telnet=telnet.result(),
              devmode=devmode.result(), keyserver=locked_key.result() is not None, locked_key=locked_key.result())

## list found TVs and let the user pick one (if there is only one, the user just has to press enter)
## found_tvs = what discovery.find_tvs() returned, raises TVError if the user gives up
def choose_tv(found_tvs):
    ips = sorted(found_tvs, key=socket.inet_aton)  ## sorted, so the numbers stay the same between runs
    print(f"found {len(ips)} TV{'s' if len(ips) > 1 else ''}:")

    ## save some seconds by asking all the TVs at the same time
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(ips)) as pool:
        tvs = list(pool.map(check_tv, ips, [found_tvs[ip] for ip in ips]))
    for number, tv in enumerate(tvs, 1):
        print(f"  {number}) {tv}")
    try:
        if len(tvs) == 1:
            input("press enter to continue (CTRL+C to quit) ")
            return tvs[0]
        while True:
            answer = input(f"which TV? type its number (1-{len(tvs)}) and press enter: ").strip()
            if answer.isdigit() and 1 <= int(answer) <= len(tvs):
                return tvs[int(answer) - 1]
    except (KeyboardInterrupt, EOFError):
        raise TVError("\nno TV selected, bye")


## convert to comparable version
## so something like "if (11, 0) <= version_number(tv.webos) < (11, 2):" works
def version_number(version):
    return tuple(int(part) for part in re.findall(r"\d+", version))
