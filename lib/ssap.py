## boilerplate code to talk to the TV via SSAP (which requires websockets) - wss://TV:3001 + some pre-made functions to extract specific info via ssap
##
## websocket implementation is a bit boilerplae-y, but we only need standard library :)
##
## usage: from lib import ssap -> with ssap.WebSocket(tv.ip) as ws: ssap.hello(ws), ssap.register(ws), ssap.app_ids(ws), ssap.ota_id(ws), ssap.close(ws, ...), ssap.launch(ws, ...)

import base64, json, os, socket, ssl

from .console import orange
from .errors import LauncherError


## the TV answered our SSAP request with an error
class SSAPError(LauncherError):
    pass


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
        try:
            data = self.reader.read(size)
        except socket.timeout:
            ## a makefile reader refuses to read ever again after a timeout, so take a fresh one for the next receive()
            ## (like after ssap.close, when the TV didn't answer - it sent nothing, so we don't miss anything)
            self.reader.close()
            self.reader = self.sock.makefile("rb")
            raise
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
def hello(ws, timeout=10):
    ws.send({"type": "hello", "payload": {}})
    while True:
        msg = ws.receive(timeout=timeout)
        if msg.get("type") == "hello":
            # print(gray(f"hello response: {json.dumps(msg, indent=2)}"))
            return (msg.get("payload") or {}).get("deviceOSReleaseVersion", None)

## pair with the TV and get the client key
## with the client key from last time the TV lets us in without the pairing prompt (an unknown key just gets the prompt again)
def register(ws, client_key=None):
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
            raise SSAPError(f"the TV rejected our SSAP registration: {msg.get('error') or 'no reason given'}")
        if payload.get("pairingType"):
            print("accept the pairing prompt on the TV ...", flush=True)

## ask the TV for its firmware version (which is NOT the same thing as the webOS version)
def firmware_version(ws):
    ws.send({"id": "firmware", "type": "request", "uri": "ssap://config/getConfigs",
             "payload": {"configNames": ["tv.nyx.firmwareVersion"]}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") != "firmware":
            continue
        payload = msg.get("payload") or {}
        version = (payload.get("configs") or {}).get("tv.nyx.firmwareVersion")
        if not version:
            print(orange(f"could not read the firmware version (you are probably on webos 4 or lower): {msg.get('error') or json.dumps(payload)}"))
        return version

## get TV's OTA ID (like "HE_DTV_W23M_AFADATAA")
## very useful in bug reports to identify the exact model family
def ota_id(ws):
    ws.send({"id": "otaid", "type": "request", "uri": "ssap://config/getConfigs",
             "payload": {"configNames": ["tv.nyx.otaId"]}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") != "otaid":
            continue
        payload = msg.get("payload") or {}
        ota = (payload.get("configs") or {}).get("tv.nyx.otaId")  ## a missing config comes back in "missingConfigs" instead
        if not ota:
            print(orange(f"could not read the OTA ID (you are probably on webos 4 or lower): {msg.get('error') or json.dumps(payload)}"))
        return ota

## returns (hardware region, country, LG Services Country)
def region(ws):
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

## fetch installed apps from the TV (to give the user more friendly message if his favourite app he wants to launch is missing / not installed yet)
def app_ids(ws):
    ws.send({"id": "apps", "type": "request", "uri": "ssap://com.webos.applicationManager/listApps", "payload": {}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") != "apps":
            continue
        payload = msg.get("payload") or {}
        if msg.get("type") == "error" or payload.get("returnValue") is False:
            raise SSAPError(f"the TV refused to list its apps: {msg.get('error') or payload.get('errorText') or 'no reason given'}\n{json.dumps(msg)}")
        return {app.get("id") for app in payload.get("apps") or []}

def launch(ws, app_id, params):
    ws.send({"id": "launch", "type": "request", "uri": "ssap://system.launcher/launch",
             "payload": {"id": app_id, "params": params}})
    while True:
        msg = ws.receive(timeout=15)
        if msg.get("id") == "launch":
            if msg.get("type") == "error":
                raise SSAPError(f"the TV refused to launch {app_id}: {msg.get('error') or 'no reason given'}\n{json.dumps(msg)}")
            return

## close the app if it runs: launching an app that already runs doesn't recreate its window, so the user would stare at the old page
## best effort: returns silently when the app wasn't running (the TV answers with an error) or the TV doesn't answer in 5 s
def close(ws, app_id):
    try:
        ws.send({"id": "close", "type": "request", "uri": "ssap://system.launcher/close", "payload": {"id": app_id}})
        while True:
            msg = ws.receive(timeout=5)
            if msg.get("id") == "close":
                return  ## closed, or it wasn't running - either way it doesn't run now
    except OSError:  ## no answer (the timeout is an OSError too)
        return
