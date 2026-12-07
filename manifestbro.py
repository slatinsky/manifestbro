#!/usr/bin/env python3

## Launch a website on your webos TV using tinybrowser, the easy way
##
## store your webpage in folder named "webroot" next to this script
##
## Needs Python 3.8+
##
## Usage: python3 manifestbro.py [--local-ip 192.168.77.167] [--local-port 50000] [--tv-ip 192.168.77.113] [--passphrase A1B2C3] [--method manigestbro] [--app com.webos.app.voiceweb] [--param URL]
##
## Help:
## python3 manifestbro.py --help
##
## made by Slada

import argparse, base64, concurrent.futures, dataclasses, http.client, http.server, json, os, re, shutil, socket, ssl, struct, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

local_port = 50000             # port which the TV will use to connect back (change using --port 50000 param)

## optional command line params. Nothing set = find the TV via SSDP
parser = argparse.ArgumentParser(description="Launch a website on your webos TV using tinybrowser, the easy way")
parser.add_argument("--local-ip", help="IP of this computer which the TV will use to connect back (default: autodetect)")
parser.add_argument("--local-port", type=int, default=local_port, help=f"port which the TV will use to connect back (default: {local_port})")
parser.add_argument("--tv-ip", help="IP of your TV (default: finds TVs via SSDP and lets you pick one)")
parser.add_argument("--passphrase", help="passphrase from the Developer Mode app on the TV, to connect via devmode (default: asks for it if needed)")
parser.add_argument("--method", choices=("auto", "manifestbro", "flipperbro"), default="auto",
                    help="rooting method: manifestbro or flipperbro")
parser.add_argument("--app", metavar="APP",help="(advanced users) app to display our html")
parser.add_argument("--param", metavar="PARAM",help="(advanced users) launch param to launch our app")
args = parser.parse_args()
if not 0 < args.local_port < 65536:
    parser.error(f"--local-port must be between 1 and 65535, not {args.local_port}")
local_port = args.local_port

## dependencies we fetch if we don't have them yet: telnetd and hbc.ipk from
## the webosbrew org, and the flipper helper binary from this project's own
## github releases (the "flipper release" workflow builds it from flipper.c)
downloads = {
    "webroot/assets/telnetd": "https://raw.githubusercontent.com/webosbrew/webos-homebrew-channel/main/services/bin/telnetd",
    "webroot/assets/hbc.ipk": "https://github.com/webosbrew/webos-homebrew-channel/releases/download/v0.8.0/org.webosbrew.hbchannel_0.8.0_all.ipk",
    ## releases/latest always points at the newest flipper release - the script
    ## would need a new url every time we rebuild flipper without it
    "webroot/assets/flipperbro/flipper": "https://github.com/slatinsky/manifestbro/releases/latest/download/flipper",
}

## check that we have all these required files
required_files = [
    "webroot/assets/hbc.ipk",
    "webroot/assets/telnetd",
    "webroot/assets/autoroot-template.sh",

    "webroot/manifestbro.html",
    "webroot/assets/manifestbro/install-hbchannel-template.sh",
    "webroot/assets/manifestbro/install.manifest.json",
    "webroot/assets/manifestbro/install.service",

    "webroot/flipperbro.html",
    "webroot/assets/flipperbro/flipper",
    "webroot/assets/flipperbro/race-service-template.js",
    "webroot/assets/flipperbro/run-autoroot.sh",
    "webroot/assets/flipperbro/stage.sh",
]

## download hbc.ipk and telnetd dependencies
## a bit of boilerplate, becase we would like to keep this code without external dependencies (requests)
script_dir = os.path.dirname(os.path.abspath(__file__))

## handle windows weirdness with ANSI colors
if os.name == "nt":
    os.system("")  ## turns on ANSI colors in cmd.exe
sys.stdout.reconfigure(errors="replace")

## every run keeps its own logs folder next to this script (in "logs/" folder):
## logs from this python3 scripts are in launcher.log
## the TV pushes its own log files to the /logs endpoint once it is done with us - rooted or not -
## very useful for bug reports or debugging
run_logs_dir = os.path.join(script_dir, "logs", f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{local_port}")
os.makedirs(run_logs_dir, exist_ok=True)

launcher_log = open(os.path.join(run_logs_dir, "launcher.log"), "w", errors="replace")
class Tee:  ## writes to the console and to the run's launcher.log at the same time
    def __init__(self, original):
        self.original, self.log = original, launcher_log  ## one shared handle: two handles would clobber each other's writes
    def write(self, text):
        self.original.write(text)
        self.log.write(re.sub(r"\033\[[0-9;]*m", "", text))  ## the file gets the text without the color codes
        self.log.flush()
    def flush(self):
        self.original.flush()
sys.stdout, sys.stderr = Tee(sys.stdout), Tee(sys.stderr)
print(f"keeping the logs of this run in {os.path.relpath(run_logs_dir, script_dir)}")


## a hacky way to let windows update its trusted root certificate store.
## if we get certificate error on windows, we will call curl.exe which will as a side effect update the store, then we will redownload the real file with those updated certificates
## fixes https://github.com/slatinsky/manifestbro/issues/5
def open_url(url):
    try:
        return urllib.request.urlopen(url, timeout=30)
    except urllib.error.URLError as error:
        if sys.platform != "win32" or not isinstance(error.reason, ssl.SSLCertVerificationError):
            raise
    subprocess.run(["curl.exe", "--head", "--location", "--silent", "--max-time", "30", url], stdout=subprocess.DEVNULL)
    ## new SSL context: an SSL context only knows the certificates that were there when it was created
    return urllib.request.urlopen(url, timeout=30, context=ssl.create_default_context())

for rel_path, url in downloads.items():
    full_path = os.path.join(script_dir, *rel_path.split("/"))
    if os.path.isfile(full_path):
        continue  ## already downloaded
    print(f"downloading {rel_path} from {url}")
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    tmp_path = full_path + ".part"
    try:
        with open_url(url) as response:
            data = response.read()
        with open(tmp_path, "wb") as f:
            f.write(data)
        os.replace(tmp_path, full_path)  ## name the file without .part only after the download
    except (OSError, http.client.HTTPException) as error:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)  ## delete partial .part file on error
        sys.exit(f"could not download {rel_path} from {url}: {error}\ndownload it yourself and put it at {full_path}")

## make sure no required file is now missing
missing = [rel_path for rel_path in required_files if not os.path.isfile(os.path.join(script_dir, *rel_path.split("/")))]
if missing:
    sys.exit("these required files are missing:\n  " + "\n  ".join(missing) +
             "\nput your webpage at webroot/manifestbro.html, and keep the webroot/assets files next to it.")


def gray(text):
    return f"\033[90m{text}\033[0m"

def orange(text):
    return f"\033[38;5;208m{text}\033[0m"

def red(text):
    return f"\033[31m{text}\033[0m"


## wrong CRLF line ending issue on windows should be already fixed by adding .gitattributes file,
## but convert the files just in case before we start using them
## bad line endings break shell scripts and D-Bus service file

crlf_fixed = []
for rel_path in required_files:
    ## do not match the binaries (fix only these files)
    if not rel_path.endswith((".sh", ".service", ".json", ".js")):
        continue
    full_path = os.path.join(script_dir, *rel_path.split("/"))
    with open(full_path, "rb") as file:
        data = file.read()
    if b"\r\n" not in data:  ## the file already has correct line endings
        continue
    with open(full_path, "wb") as file:
        file.write(data.replace(b"\r\n", b"\n"))
    crlf_fixed.append(rel_path)
if crlf_fixed:
    print(orange(f"fixed windows CRLF line endings in: {', '.join(crlf_fixed)} (the TV cannot run files with them)"))


## save a key file that only the current user can read (ssh refuses keys that other users can read ... and it is a secret anyway)
def write_private_file(path, data):
    with open(path, "wb") as f:
        f.write(data)
    if os.name == "nt":  ## windows: the file inherits the permissions of the folder, so remove them and allow only us
        subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}:F"],
                       stdout=subprocess.DEVNULL)
    else:
        os.chmod(path, 0o600)


## ------------------------ start of devmode SSH ------------------------

## devmode needs the ssh and ssh-keygen commands of the OS (OpenSSH client)
## returns True if we have both of them, otherwise tells the user how to get them and returns False
def is_ssh_available():
    missing = [command for command in ("ssh", "ssh-keygen") if not shutil.which(command)]
    if not missing:
        return True

    if "com.termux" in sys.prefix:  ## android
        how_to_install = 'run "pkg install openssh -y"'
    elif os.name == "nt":           ## windows
        how_to_install = 'add "OpenSSH Client" in Settings -> Optional features, then open a new terminal'
    else:                           ## linux, mac
        how_to_install = 'install the OpenSSH client with your package manager (for example "sudo apt install openssh-client")'
    print(orange(f"can't connect via devmode, these commands are missing: {', '.join(missing)}\n"
                 f"to fix it, {how_to_install} and run this again"))
    return False


## save the TV's locked SSH key as tv.devmode_key_path and try to unlock it with the passphrase
## (ssh-keygen -p removes the passphrase from the key file, but only if the passphrase is right)
## returns the passphrase that worked, or None
def unlock_key(tv, passphrase):
    for attempt in {passphrase, passphrase.upper()}:  ## as typed, and uppercased (in case it was typed in lowercase)
        write_private_file(tv.devmode_key_path, tv.locked_key)
        if subprocess.run(["ssh-keygen", "-q", "-p", "-P", attempt, "-N", "", "-f", tv.devmode_key_path],
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return attempt
    return None

## does the saved devmode key let us in? (it won't if the TV has a different key now)
def ssh_works(tv):
    try:
        return subprocess.run(ssh_command(tv, "true"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False

## make sure we have a working devmode key: the one saved next to this script from last time,
## or else the one from the key server, unlocked with the passphrase (and saved for next time)
## returns True if we can run commands on the TV with run_on_tv
def devmode_login(tv, passphrase=None):
    if os.path.exists(tv.devmode_key_path):
        if ssh_works(tv):
            print(f"using the saved devmode key {os.path.basename(tv.devmode_key_path)}")
            return True
        print(gray(f"the saved devmode key {os.path.basename(tv.devmode_key_path)} doesn't work anymore"))

    if not tv.locked_key:
        print(orange('devmode is on, but its key server is off. To connect via devmode, turn on "Key Server" in the Developer Mode app on the TV'))
        return False

    ## ask for the passphrase until it unlocks the key
    while True:
        if not passphrase:
            try:
                passphrase = input("type passphrase here (from TV devmode app) and press enter: ").strip()
            except (KeyboardInterrupt, EOFError):  ## nicer msg on ctrl+c / ctrl+d / ctrl+z+enter on win
                sys.exit("\nno passphrase entered, bye")
        matched = unlock_key(tv, passphrase)
        if matched:
            print(f"passphrase {matched} unlocked the devmode key, saved it as {os.path.basename(tv.devmode_key_path)} for next time")
            return True
        print(f"passphrase {passphrase} does not match, try again")
        passphrase = None  ## so we ask next time, even when the wrong one came from --passphrase

## the ssh command line to run a shell command as prisoner on the TV
def ssh_command(tv, command):
    return [
        "ssh", "-i", tv.devmode_key_path, "-p", "9922", "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR",   ## /dev/null works on windows too, weird right?
        ## because the devmode on the TV runs very old OpenSSH 6.1p1 from 2012, we have to enable weak cyphers
        "-o", "HostKeyAlgorithms=+ssh-rsa", "-o", "PubkeyAcceptedKeyTypes=+ssh-rsa",
        ## timeout in case something fails:
        "-o", "ConnectTimeout=10",  ## the TV is off / wrong IP / firewalled (the connection never opens)
        "-o", "BatchMode=yes",      ## we don't like keyboard-interactive auth in scripts (especially when we keep stdin open)
        "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3",  ## the TV goes away mid-command (unplugged, sleep, wifi died)
        "prisoner@" + tv.ip, command,
    ]

## this is just a small wrapper to run shell commands as prisoner on the TV
def run_on_tv(tv, command, give_up_after=30):
    ## stdin has to stay open, else that would cancel our luna-send-pub commands
    ssh = subprocess.Popen(ssh_command(tv, command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    ## failsafe if the ssh hangs despite all those cli params we have passed above (this step should not be needed)
    ## we can simply block here, because the background thread keeps answering the TV while we wait
    try:
        ssh.wait(give_up_after)
    except subprocess.TimeoutExpired:
        ssh.kill()
        sys.exit(f"the TV {tv.ip} did not finish our command in {give_up_after} s, giving up: {command}")

    ## 255 = ssh itself gave up (not our command), print better error instead of returning an empty answer
    if ssh.returncode == 255:
        sys.exit(f"ssh could not talk to the TV {tv.ip}: {ssh.stderr.read().decode().strip()}")
    return ssh.stdout.read().decode()


## ------------------------ end of devmode SSH ------------------------


## configure static fileserver (serving from webroot folder next to this python file)
webroot = os.path.join(script_dir, "webroot")
os.chdir(webroot)
http.server.ThreadingHTTPServer.request_queue_size = 128

page_is_done = threading.Event()  ## the page asked us to quit (see /exit below), so the main thread can stop waiting

## state shared between the flipperbro race and the http endpoints it talks to
flipperbro_state = {"stop": False, "final": None, "page_loaded": False, "staged": False, "won": threading.Event(),
                    "autoroot_rc": "", "done": threading.Event(),
                    "message": None, "lock": threading.Lock()}

## show a progress line on the race page (it polls /status for the newest message)
def tell_page(message):
    with flipperbro_state["lock"]:
        flipperbro_state["message"] = message

## the installer script (running as root on the TV) reports to /rooted, and the
## manifestbro page polls the same url to show the result on the TV screen
root_report = {"rooted": False, "uid": None, "rc": None}

## the *-template files are incomplete on disk: we fill the blanks in right
## before serving them, so what the TV downloads just works:
##   - install-hbchannel-template.sh gets our address, so the installer can
##     report back over http once it runs as root
##   - autoroot-template.sh is shared by both flows: the folder in the url says
##     which branding (flipperbro or manifestbro) to use
## returns the finished file, or None if the url asks for no template
def filled_in_body(path):
    if path == "/assets/manifestbro/install-hbchannel.sh":
        with open(os.path.join(webroot, "assets/manifestbro/install-hbchannel-template.sh"), "rb") as file:
            return file.read().replace(b"__MANIFESTBRO_SERVER__", f"http://{my_ip}:{local_port}".encode())
    if path in ("/assets/manifestbro/autoroot.sh", "/assets/flipperbro/autoroot.sh"):
        with open(os.path.join(webroot, "assets/autoroot-template.sh"), "rb") as file:
            return file.read().replace(b"__BRAND__", path.split("/")[2].encode())
    return None

class RequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        body = filled_in_body(url.path)  ## a *-template file with the blanks filled in, or None
        if body is not None:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if url.path == "/flipperbro.html":  ## the flipperbro status page is on screen, so the launch worked
            with flipperbro_state["lock"]:
                flipperbro_state["page_loaded"] = True
        ## after we are done, we will auto close the server, so the user does't have to CTRL+C
        if url.path == "/exit":
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            print("bye", flush=True)
            page_is_done.set()
            return

        if url.path == "/won":  ## the race payload runs as root on the TV - this ping means it just won
            flipperbro_state["won"].set()
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        if url.path == "/done":  ## run-autoroot.sh pings autoroot's exit code here the moment autoroot.sh finishes
            with flipperbro_state["lock"]:
                flipperbro_state["autoroot_rc"] = urllib.parse.parse_qs(url.query).get("rc", [""])[0]
            flipperbro_state["done"].set()
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        if url.path == "/rooted":  ## the installer runs as root on the TV and reports here (the page polls the same url)
            query = urllib.parse.parse_qs(url.query)
            if "tv" in query:  ## the installer pings with ?tv=1, the page polls without it
                if "uid" in query:
                    ## set rooted before uid, so a page poll landing between these two
                    ## lines can never see the uid without the rooted answer with it
                    if query["uid"][0] == "0" and not root_report["rooted"]:
                        root_report["rooted"] = True
                        print("ROOTED: the installer is running as root", flush=True)
                    root_report["uid"] = query["uid"][0]
                if "rc" in query:
                    root_report["rc"] = query["rc"][0]
                    if query["rc"][0] == "0":
                        print("rooting complete - reboot the TV to keep root", flush=True)
                    else:
                        print(red(f"rooting failed: the installer exited with code {query['rc'][0]} (the TV screen shows what went wrong)"), flush=True)
            body = json.dumps(root_report).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if url.path == "/status":  ## the race page asks what to do (and what to tell the user)
            with flipperbro_state["lock"]:
                body = json.dumps({"stop": flipperbro_state["stop"], "message": flipperbro_state["message"],
                                   "staged": flipperbro_state["staged"]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if url.path != "/log":
            return super().do_GET()

        ## print messages from the page's /log?m=... nicely (decoded and in gray)
        for message in urllib.parse.parse_qs(url.query, keep_blank_values=True).get("m", []):
            print(gray(f"[page] {message}"), flush=True)
        self.send_response(204)                        ## make the requester happy with nice 204 status code
        self.send_header("Cache-Control", "no-store")  ## no cache, if the sender page would want to send the same msg twice
        self.end_headers()

    def do_POST(self):  ## the race page posts its final report, the TV posts its log files
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/logs":  ## the TV pushes one of its log files (its name in ?name=) into our logs folder
            name = re.sub(r"[^a-zA-Z0-9.-]", "_", urllib.parse.parse_qs(url.query).get("name", ["log"])[0]).lstrip(".") or "log"
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            with open(os.path.join(run_logs_dir, name), "wb") as file:
                file.write(body)
            print(gray(f"[logs] the TV sent {name} ({len(body)} bytes)"), flush=True)
            self.send_response(204)
            self.end_headers()
            return
        if url.path != "/report":
            self.send_response(404)
            self.end_headers()
            return
        try:
            report = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            with flipperbro_state["lock"]:
                flipperbro_state["final"] = report
            print(gray(f"[page] race finished: {report.get('finishReason')} {json.dumps(report.get('resultCounts', {}), sort_keys=True)}"), flush=True)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"{}")
        except Exception:
            self.send_response(400)
            self.end_headers()

    def do_HEAD(self):  ## the page checks every file with a HEAD request before downloading it
        body = filled_in_body(urllib.parse.urlsplit(self.path).path)
        if body is not None:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return
        super().do_HEAD()

    def log_request(self, code="-", size="-"):
        if urllib.parse.urlsplit(self.path).path not in ("/log", "/logs", "/status", "/report", "/won", "/done", "/rooted"):  ## we already printed log msg nicely, so don't print it again
            super().log_request(code, size)

http.server.ThreadingHTTPServer.allow_reuse_address = os.name != "nt"  ## handle windows weirdness
try:
    http_server = http.server.ThreadingHTTPServer(("", local_port), RequestHandler)
except OSError as error:
    ## tell the user nicely that the port is already taken in this castle
    sys.exit(f"port {local_port} is already used by another program: {error}\n"
             f"pick another one with --local-port and allow it in the firewall if you use one. Or close the program that listens on {local_port} ")

## answer the TV in the background from now on, so we never have to think about it again
threading.Thread(target=http_server.serve_forever, daemon=True).start()




## ------------------------ start of ssap boilerplate ------------------------
## WebSocket client boilerplate to send and receive SSAP's JSON messages (so we don't need external websocket dependency)
class WebSocket:
    def __init__(self, host, port=3001, timeout=10):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.check_hostname = False      ## the TV uses a self-signed certificate
        tls.verify_mode = ssl.CERT_NONE
        self.sock = tls.wrap_socket(socket.create_connection((host, port), timeout=timeout), server_hostname=host)
        self.reader = self.sock.makefile("rb")

        ## a websocket starts as a normal HTTP request, which the TV answers with "101 Switching Protocols"
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        status = self.reader.readline()
        if not status.startswith(b"HTTP/1.1 101"):
            raise OSError(f"the TV refused the websocket: {status!r}")
        while self.reader.readline() not in (b"\r\n", b""):
            pass  ## skip the rest of the response headers

    def send(self, message):
        self._send_frame(0x1, json.dumps(message).encode())

    def receive(self, timeout):
        """wait for the next JSON message from the TV"""
        self.sock.settimeout(timeout)
        while True:
            byte0, byte1 = self._read(2)
            opcode, length = byte0 & 0x0F, byte1 & 0x7F  ## the TV never masks its frames
            if length == 126:
                length = int.from_bytes(self._read(2), "big")
            elif length == 127:
                length = int.from_bytes(self._read(8), "big")
            payload = self._read(length)
            if opcode == 0x1:    ## text
                return json.loads(payload)
            if opcode == 0x8:    ## close (a 2 byte code, then the reason as text)
                raise OSError(f"the TV closed the connection: {payload[2:].decode(errors='replace') or 'no reason given'}")
            if opcode == 0x9:    ## ping -> answer with pong
                self._send_frame(0xA, payload)

    def _read(self, size):
        data = self.reader.read(size)
        if len(data) < size:
            raise OSError("the TV closed the connection")
        return data

    def _send_frame(self, opcode, payload):
        if len(payload) < 126:
            header = bytes([0x80 | opcode, 0x80 | len(payload)])
        else:  ## our messages are always shorter than 64 KB
            header = bytes([0x80 | opcode, 0x80 | 126]) + len(payload).to_bytes(2, "big")
        mask = os.urandom(4)  ## clients must XOR what they send with 4 random bytes
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def close(self):
        self.reader.close()
        self.sock.close()

    def __enter__(self):  ## so we can use "with WebSocket(...) as ws:" and it closes itself
        return self

    def __exit__(self, *error):
        self.close()


## SSAP manifest (this is not THAT manifest, just SSAP one)
MANIFEST = {
    "manifestVersion": 1,
    "appVersion": "1.0",
    "appId": "com.manifestbro",
    "vendorId": "slada",
    "localizedAppNames": {"": "manifestbro"},
    "localizedVendorNames": {"": "slada"},
    "permissions": [
        "LAUNCH",
        "CLOSE",
        "READ_APP_STATUS",
        "READ_INSTALLED_APPS",
        "READ_RUNNING_APPS",
        "READ_SETTINGS",
    ],
}

## ask the TV for its webOS version
def ssap_hello(ws, timeout=10):
    ws.send({"type": "hello", "payload": {}})
    while True:
        msg = ws.receive(timeout=timeout)
        if msg.get("type") == "hello":
            # print(gray(f"hello response: {json.dumps(msg, indent=2)}"))
            return (msg.get("payload") or {}).get("deviceOSReleaseVersion", None)

## pair with the TV and get the client key
## with the client key from last time the TV lets us in without the pairing prompt (an unknown key just gets the prompt again)
def ssap_register(ws, client_key=None):
    payload = {"forcePairing": False, "pairingType": "PROMPT", "manifest": MANIFEST}
    if client_key:
        payload["client-key"] = client_key
    ws.send({"id": "register", "type": "register", "payload": payload})
    while True:
        msg = ws.receive(timeout=60)
        payload = msg.get("payload") or {}
        if msg.get("type") == "registered":
            return payload.get("client-key")
        if msg.get("type") == "error":
            raise OSError(msg.get("error") or "registration rejected")
        if payload.get("pairingType"):
            print("accept the pairing prompt on the TV ...", flush=True)

## ask the TV for its firmware version (which is NOT the same thing as the webOS version)
def ssap_firmware_version(ws):
    ws.send({"id": "firmware", "type": "request", "uri": "ssap://config/getConfigs",
             "payload": {"configNames": ["tv.nyx.firmwareVersion"]}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") != "firmware":
            continue
        payload = msg.get("payload") or {}
        version = (payload.get("configs") or {}).get("tv.nyx.firmwareVersion")
        if not version:
            print(orange(f"could not read the firmware version: {msg.get('error') or json.dumps(payload)}"))
        return version

def ssap_region(ws):
    names = ["tv.model.hwSettingGroup", "system.country", "system.smartServiceCountry"]
    ws.send({"id": "region", "type": "request", "uri": "ssap://config/getConfigs", "payload": {"configNames": names}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") != "region":
            continue
        configs = (msg.get("payload") or {}).get("configs") or {}
        if len(configs) < len(names):
            print(orange(f"could not read all of the region info: {msg.get('error') or json.dumps(msg.get('payload'))}"))
        return tuple(configs.get(name) for name in names)

def ssap_launch(ws, app_id, params):
    ws.send({"id": "launch", "type": "request", "uri": "ssap://system.launcher/launch",
             "payload": {"id": app_id, "params": params}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") == "launch":
            if msg.get("type") == "error":
                print(red(f"the TV refused to launch {app_id}: {msg.get('error') or 'no reason given'}"))
                sys.exit(json.dumps(msg))
            return

## close an app (best effort), so launching it again gets a fresh window instead of the old one
def ssap_close(ws, app_id):
    ws.send({"id": "close", "type": "request", "uri": "ssap://system.launcher/close",
             "payload": {"id": app_id}})
    try:
        while True:
            msg = ws.receive(timeout=5)
            if msg.get("id") == "close":
                return  ## the app was running and is now closed
    except OSError:
        return      ## the app was not running (or the TV did not answer), nothing to close

## ------------------------ end of ssap boilerplate ------------------------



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

    ## keys we save next to this script, so the user has to pair only the first time (with IP in the name, in case the user has multiple TVs)
    @property
    def devmode_key_path(self):  ## unlocked devmode SSH key for "ssh -i"
        return os.path.join(script_dir, f"{self.ip}_devmode.key")

    @property
    def ssap_key_path(self):     ## SSAP client key, so the TV doesn't show the pairing prompt again
        return os.path.join(script_dir, f"{self.ip}_ssap.key")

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
        with WebSocket(ip, timeout=4) as ws:
            return ssap_hello(ws, timeout=4)
    except Exception:
        return None  ## it will fail if the TV is in "Active Standby"


## does the TV accept connections on this TCP port?
def port_open(ip, port):
    try:
        socket.create_connection((ip, port), timeout=2).close()
        return True
    except OSError:
        return False

## if "key server" is turned on in the devmode app, the TV returns locked rsa key (unlockable the passphrase shown in the devmode app)
## returns the locked key, or None if the key server is off
def fetch_locked_key(ip):
    try:
        with urllib.request.urlopen(f"http://{ip}:9991/webos_rsa", timeout=2) as response:
            key = response.read()
    except (OSError, http.client.HTTPException):  ## HTTPException = the TV answered something that is not HTTP
        return None
    return key if b"PRIVATE KEY" in key else None  ## something else listens on 9991, not the key server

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

## list fount TVs and let the user pick one (if there is only one, the user just has to press enter)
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
        sys.exit("\nno TV selected, bye")


## search for tvs with SSDP (if --tv-ip is not set)
if args.tv_ip:
    print(f"using TV IP {args.tv_ip} from the command line, skipping SSDP discovery")
    tv = check_tv(args.tv_ip)
    print(f"TV: {tv}")
else:
    print("discovering TVs via SSDP")
    finder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    finder.settimeout(1)  ## one second for the replies shall be enough for MX: 1

    ## broadcast to all the adapters, not only to the default one
    ## this it a messy logic, because we want to support all the platforms
    ## 0.0.0.0 = the default adapter, works everywhere. Finding the others differs from platform to platform
    adapters = [("default", socket.inet_aton("0.0.0.0"))]  ## (name for the messages, value for IP_MULTICAST_IF)
    if sys.platform in ("linux", "android"):
        ## linux (termux is linux too) - pick the adapters by index (struct ip_mreqn)
        try:
            adapters += [(name, struct.pack("=8xi", index)) for index, name in socket.if_nameindex()]
        except OSError as error:
            ## android 11+ (termux) doesn't allow apps to list the adapters - PermissionError: [Errno 13]
            print(gray(f"can't list the adapters ({error}), sending SSDP discovery message only via the default adapter"))
    else:
        ## for windows and mac the hostname resolves to the IPs of (some of) the adapters
        ## (their kernels don't know ip_mreqn, and python's stdlib offers no other way to
        ## pick a multicast adapter by its name - linux can't use this trick either,
        ## its hostname often resolves only to loopback (127.0.1.1 on debian/ubuntu))
        ## (on mac the hostname may not resolve at all, then the default adapter has to do)
        try:
            adapters += [(ip, socket.inet_aton(ip)) for ip in socket.gethostbyname_ex(socket.gethostname())[2]]
        except OSError:
            pass  ## the hostname doesn't resolve, 0.0.0.0 fallback should "save" us
    for name, adapter in adapters:
        try:
            print(gray(f"sending SSDP discovery message via adapter {name}"))
            finder.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, adapter)
            finder.sendto(b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\n'
                          b'ST: urn:lge-com:service:webos-second-screen:1\r\n\r\n', ("239.255.255.250", 1900))
        except OSError as error:  ## this adapter can't send multicast
            print(gray(f"skipping SSDP discovery via adapter {name} because of error {error}"))
    found_tvs = {}  ## TV IP -> URL of its UPnP description (from "Location:" line of the resp)
    while True:
        try:
            answer, (ip, port) = finder.recvfrom(1024)
        except socket.timeout:
            break  ## no more answers
        location = re.search(rb"(?im)^location:\s*(\S+)", answer)
        found_tvs.setdefault(ip, location.group(1).decode() if location else None)

    if found_tvs:
        tv = choose_tv(found_tvs)
    else:
        ## SSDP found nothing (router blocks multicast?, VPN?, mystery issue?), so ask the user for the IP, like we ask them for the passphrase
        print("No LG TVs found via SSDP. Is the TV on? Is it connected to the same network as your computer? VPN turned off?")
        tv_ip = None
        while not tv_ip:
            try:
                tv_ip = input("type TV IP here (from settings->system->network) and press enter: ").strip()
            except (KeyboardInterrupt, EOFError):
                sys.exit("\nno TV IP entered, bye")
        tv = check_tv(tv_ip)
        print(f"TV: {tv}")


## where should the TV connect back to?
if args.local_ip:
    my_ip = args.local_ip
    print(f"using my IP {my_ip} from the command line, skipping autodetection")
else:
    ## let's be lazy and fake that we are about to send UDP to the TV (we won't actually send it), the OS will tell us the correct IP we would send it from
    try:
        udp_faker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_faker.connect((tv.ip, 80))
        my_ip = udp_faker.getsockname()[0]
    except OSError as error:  ## no route to the TV at all (vpn swallowing its subnet, TV on another network, ...)
        sys.exit(f"could not find my IP for talking to the TV {tv.ip}: {error}\n"
                 "pass it with --local-ip and run again")
    print(f"my IP to connect to {tv.ip} is {my_ip}")





## ------------------------ start of flipperbro ------------------------

## root for webOS 7.6.0 (firmware >= 04.60.92).
##
## high level overview:
## We race jsserver: the race page keeps asking jsserver
## to run the service behind a symlink that a native flipper
## process flips between the real devmode service and our payload. When jsserver
## looks at the symlink at just the right moment, it runs our service.js as
## root, which then starts autoroot.sh which installs the homebrew channel and
## persists root.

## is the race page on screen yet? (it is once it asks our server for itself)
def wait_for_page(seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        with flipperbro_state["lock"]:
            if flipperbro_state["page_loaded"]:
                return True
        time.sleep(0.2)
    with flipperbro_state["lock"]:
        return flipperbro_state["page_loaded"]

def flipperbro(ws, tv, my_ip):
    if not tv.devmode:
        sys.exit(red("turn on 'Dev Mode status' in the devmode app on the TV, then run this again"))
    ## flipperbro requires symlin setup via devmode
    ## ask for passphrase and connect
    if not (is_ssh_available() and devmode_login(tv, args.passphrase)):  ## --passphrase from the command line (if set)
        sys.exit(red("the race needs devmode ssh, which did not work (see the messages above)"))
    ## the TV info it prints helps us A LOT when someone tells us "your app doesn't work"
    info_request = json.dumps({"keys": ["modelName", "otaId", "firmwareVersion", "sdkVersion"]})
    tv_info = json.loads(run_on_tv(tv, f"/usr/bin/luna-send-pub -n 1 luna://com.webos.service.tv.systemproperty/getSystemInfo '{info_request}'") or "{}")
    print(f"the TV {tv.ip} is {tv_info.get('modelName')} (otaId {tv_info.get('otaId')}, "
        f"firmware {tv_info.get('firmwareVersion')}, sdkVersion {tv_info.get('sdkVersion')})")


    app = args.app or "com.webos.app.adoverlayex"  ## adoverlayex is a nice app (we <3 adoverlayex; we hate ads) that has perms to call jsserver, it will host our race html page
    launch_param = args.param or "interactiveUrl"
    base = f"/tmp/flipperbro-race-{int(time.time())}"  ## each attempt HAS TO BE a unique dir to bust cache in jsserver
    server = f"http://{my_ip}:{local_port}"

    with flipperbro_state["lock"]:
        flipperbro_state.update(stop=False, final=None, page_loaded=False, message=None, staged=False)
    flipperbro_state["won"].clear()

    ## is adoverlayex is already running, launching it again won't work.
    ## ... and the user may try to relaunch it in the unlikely scenario when the race won't succeed
    ## so first close it, to handle this case. After closing it, the TV has no problems to launch new adoverlayex immediatelyy
    print(f"closing {app} (if it is still running)")
    ssap_close(ws, app)

    try:
        ## we don't need the race page up at this stage yet (while we will be staging the symlinks),
        ## but it is just user friendly to show something while we are setting things up
        ## 
        ## the page will at first show info that the computer is preparing the race and waits for our go-ahead
        ## the race page gets it's status from /status enpoint hosted
        ## (everything else the page needs to know is already in its launch url or written inside the page)
        page = f"{server}/flipperbro.html?" + urllib.parse.urlencode({"base": base})
        print(f"launching the race page in {app} -> {launch_param}:{page}")
        ssap_launch(ws, app, {launch_param: page})   
        if not wait_for_page(10):
            ssap_close(ws, app)
            sys.exit(red(f"{app} did not open the race page"))

        ## stage the race on the TV: stage.sh curls all the race files from our own
        ## http server (the TV has curl cmd available)

        ## the stage script itself puts its directory into service.js and starts the flipper, which prints
        ## READY once it preallocated every race symlink.
        ## The race directory is where stage.sh lives, so it already knows the path to race dir
        print("staging the race files on the TV")
        out = run_on_tv(tv, f"mkdir -p {base} && "
                             f"curl -sS -f -o {base}/stage.sh {server}/assets/flipperbro/stage.sh 2>&1 && "
                             f"sh {base}/stage.sh {server} 2>&1",
                        give_up_after=300).strip()
        if not out.endswith("READY"):
            sys.exit(red(f"could not stage the race on the TV:\n{out}"))
        print(f"the flipper is ready in {base}")
        with flipperbro_state["lock"]:
            flipperbro_state["staged"] = True  ## the race page sees this in /status and starts racing

        ## watch the race: the payload pings our /won endpoint the very moment it runs as
        ## root, and the race page posts to /report endpoint when it gives up (after 1000 atempts).
        ## 
        ## We know for sure that the TV has the required connectivity at this step, because at the stage step above, the TV just downloaded all our race assets
        ## so it that didn't fail, other requests won't fail either.
        ##
        ## the deadline part is only covering the (unlikely) case when the TV goes away (for example if you run the script in termux and you lose wifi connectivity).
        print("racing jsserver ...")
        deadline = time.time() + 300
        while not flipperbro_state["won"].wait(2):
            if flipperbro_state["final"] or time.time() > deadline:
                reason = (flipperbro_state["final"] or {}).get("finishReason", "timed out")
                sys.exit(red(f"the race did not get root ({reason})"))
        print("ROOT CONFIRMED: the payload ran as root")
        with flipperbro_state["lock"]:
            flipperbro_state["stop"] = True  ## tell the race page it can stop now
        tell_page("installing the homebrew channel - do not turn the TV off (timeout 5 minutes)")

        ## the payload started autoroot.sh (the elevated homebrew channel installer);
        ## its wrapper pings our /done endpoint the moment it finishes (0 = the homebrew channel is installed and root survives a reboot)
        flipperbro_state["done"].clear()  ## an autoroot left over from a previous run must not answer for ours
        print("waiting for autoroot.sh (it installs the homebrew channel, that takes a while)")
        if not flipperbro_state["done"].wait(300):  ## 5 minutes - the number the page just told the user
            sys.exit(red("autoroot.sh did not finish in 5 minutes:\n"
                         + run_on_tv(tv, f"tail -c 5000 {base}/autoroot.log")))
        with flipperbro_state["lock"]:
            code = flipperbro_state["autoroot_rc"]
        if code != "0":
            tell_page("the homebrew channel install failed - see the computer's output")
            time.sleep(3)  ## give the page a moment to fetch this last message before we go
            sys.exit(red(f"root obtained, but autoroot.sh exited {code}:\n"
                         + run_on_tv(tv, f"tail -c 5000 {base}/autoroot.log")))
        print("rooting and autoroot completed successfully")
        tell_page("all done - reboot the TV now to finish rooting")
        time.sleep(3)  ## give the page a moment to fetch this last message before we go
    finally:
        ## TL;DR stop the flipper helper binary + download the logs from the TV
        ##
        ## long version:
        ## every way out of the race ends here (won, lost or failed) needing
        ## the same cleanup, all best effort over ssh - after a won autoroot
        ## the devmode app may be gone already (idk how to simulate this, so open question?),
        ## and ssh with it:
        ##  - stop the flipper: stage.sh started it with nohup, so it survives
        ##    this ssh session and on a lost race it would keep flipping
        ##    symlinks forever. stop.flag is the graceful stop - the flipper
        ##    then writes how far it got into helper.log - and the sleep gives
        ##    it a second to notice the flag and do that (it needs only ~10
        ##    ms, but without the sleep the kill below wins that race more
        ##    often than not and the line is lost). The kill is just a
        ##    failsafe for a flipper that somehow missed the flag
        ##    (overengineered to kill it if it should write with the flag, it is just one additional command).
        ##  - push the race logs to /logs before deleting them: they live in
        ##    the TV's /tmp, which is a tmpfs, so a reboot eats them - and
        ##    when the race was lost nothing ever ran as root, so
        ##    run-autoroot.sh (which pushes them after a won race) never ran:
        ##    this ssh ask is the only way they ever reach our logs/ folder.
        ##  - rm -rf the race dir, so it does not sit in the TV's RAM until
        ##    the next reboot.  (the race dir is in /tmp/, which is tmpfs and
        ##    clears up each TV reboot, but it is just nice to clear after ourselves)
        ## a failing cleanup must never mask the real outcome, and run_on_tv
        ## exits with an error when ssh is gone or stuck - so swallow that.
        try:
            run_on_tv(tv, f"touch {base}/stop.flag; sleep 1; [ -f {base}/helper.pid ] && kill $(cat {base}/helper.pid) 2>/dev/null; "
                          f"for f in {base}/autoroot.log {base}/root.log {base}/helper.log /tmp/flipperbro-root.log; do "
                          f"[ -f $f ] && curl -s -m 5 --data-binary @$f {server}/logs?name=$(basename $f) >/dev/null 2>&1; done; "
                          f"rm -rf {base}", give_up_after=60)
        except SystemExit:
            pass

## ------------------------ end of flipperbro ------------------------



## ------------------------ start of manifestbro ------------------------

def manifestbro(ws, tv, my_ip):
    page_url_manifestbro = f"http://{my_ip}:{local_port}/manifestbro.html"
    if version_number(tv.webos) < (11, 2):
        app = args.app or "com.webos.app.voiceweb"
        launch_param = args.param or "URL"
    else:
        app = args.app or "com.webos.app.tinybrowser"
        launch_param = args.param or "contentTarget"
        # app_name, app_id, params = "tinybrowser", "com.webos.app.tinybrowser", {"contentTarget": page_url}
    ssap_close(ws, app)
    print(f"launching {app} -> {launch_param}:{page_url_manifestbro}")
    ssap_launch(ws, app, {launch_param: page_url_manifestbro})
    print(f"opened {page_url_manifestbro} on the TV via {app}. CTRL+C to exit")

## ------------------------ end of manifestbro ------------------------






## convert to comparable version
## so something like "if (11, 0) <= version_number(tv.webos) < (11, 2):" works
def version_number(version):
    return tuple(int(part) for part in re.findall(r"\d+", version))


## this is the main part, where we will connect to the TV (TV will ask us if we want to allow the connection) and then we will launch our webapp in tinybrowser
## (we save the client key next to this script, so the TV asks only the first time)
##
## one whole conversation with the TV over SSAP: connect, pair, read the
## versions, and end with the right app on screen (the race page, or the
## browser). Everything the TV can hang up on lives in here, so the retry
## loop below can always start over with a fresh connection.
## (workaround for the com.webos.service.secondscreen.gateway crash -> we catch it and try again)
def talk_to_tv():
    print(f"connecting to the TV {tv.ip} over SSAP (wss://{tv.ip}:3001)")
    with WebSocket(tv.ip) as ws:
        tv.webos = ssap_hello(ws)
        print(f"the TV runs webOS {tv.webos}")

        saved_key = open(tv.ssap_key_path).read().strip() if os.path.exists(tv.ssap_key_path) else None
        client_key = ssap_register(ws, saved_key)
        print("ssap registered")
        if client_key and client_key != saved_key:
            write_private_file(tv.ssap_key_path, client_key.encode())
            print(f"saved the SSAP key as {os.path.basename(tv.ssap_key_path)} for next time")

        tv.firmware = ssap_firmware_version(ws)
        
        if tv.firmware:
            print(f"the TV runs firmware {tv.firmware}")
        if tv.webos is None:
            sys.exit("could not detect the webOS version")

        tv.region, tv.country, tv.service_country = ssap_region(ws)
        print(f"the TV is made for region {tv.region}, country is set to {tv.country}, LG Services Country to {tv.service_country}")

        ## NOW we have enough info
        if args.method == "manifestbro":
            print('you have used "--method manifestbro" - forcing the use of manifestbro method')
            manifestbro(ws, tv, my_ip)
        elif args.method == "flipperbro":
            print('you have used "--method flipperbro" - forcing the use of flipperbro method')
            flipperbro(ws, tv, my_ip)
        else:
            if tv.webos == "7.6.0" and tv.firmware and version_number(tv.firmware) >= (4, 60, 92):
                ## firmware 04.60.92 patched the basic methof, root those TVs with the race workaround
                print(f"firmware {tv.firmware} patched the manifestbro method, continuing with flipperbro method")

                flipperbro(ws, tv, my_ip)
                sys.exit()
            else:
                print(f"continuing with manifestbro method")
                manifestbro(ws, tv, my_ip)



## TL;DR com.webos.service.secondscreen.gateway can die on older webos. The fix is to just retry, it always works the second time
##
## long version:
## the SSAP service is spawned per connection (xinetd owns port 3001), so a hangup
## kills only our one connection and the next one talks to a fresh instance -
## secondscreen.gateway on freshly factory reseted 04.60.92 TVs crashes on the very first launch of the race page and the connection after that works correctly)
for attempt in range(1, 4):
    try:
        talk_to_tv()
        break  ## the app is on screen, the run continues below the loop
    except OSError as error:  ## the pairing prompt was not accepted in time, the tv hung up or went to sleep mid-talk, ...
        if attempt == 3:
            sys.exit(f"could not talk to the TV {tv.ip} in 3 attempts: {error}\n"
                     "run this again - if the TV shows a pairing prompt, accept it")
        print(orange(f"the TV hung up mid-talk ({error}), connecting again (attempt {attempt + 1} of 3)"))
        time.sleep(2)  ## give the TV a moment before we knock again
    except KeyboardInterrupt:
        sys.exit("\ncancelled, bye")

try:
    ## the background thread does all the work now, we are just waiting here until the page says it is done
    while not page_is_done.wait(0.5):
        pass
except KeyboardInterrupt:
    print("\nbye")




