## this is an extendable file server
## with templating support
##
## the idea is that we implement the shared boilerplate only once and the specific stuff can live in launcher.py or other modules
## 
## it contains 3 pre-implemented endpoints:
##   /log?m=...           the TV can send us a message, and we print the message here in the terminal (in gray) (and also in logs, see Tee in lib/logs.py)
##   POST /logs?name=...  the TV can also send us an entire file, (see save_file() in lib/logs.py)
##   /exit                sets server.page_is_done, so launcher.py knows it can quit
##
## extend this webserver externally:
## - add new templates using (server.add_template)
## - add json replies with (server.add_json_route)
## - add GET and POST handlers (server.add_get_route, server.add_post_route) and a callback when a URL is fetched (server.notify_on_get)

import functools, http.server, json, os, re, threading, urllib.parse

from . import logs
from .console import gray, orange

PLACEHOLDER = r"\{\{TEMPLATE_[A-Za-z0-9_]+\}\}"  ## like {{TEMPLATE_COMPUTERIP}}


class RequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)

        if url.path in self.server.get_callbacks:  ## tell the launcher (see Server.notify_on_get), then serve it as usual below
            try:
                self.server.get_callbacks[url.path]()
            except Exception:
                self.send_error(500, explain=f"the launcher's function for {self.path} failed, see the launcher's console")
                raise  ## so the traceback still shows up in the console (and the log file)

        if url.path in self.server.templates:
            return self.send_template(url.path, *self.server.templates[url.path])

        if url.path in self.server.json_routes:
            return self.send_json_route(self.server.json_routes[url.path], url.query)

        if url.path in self.server.get_routes:
            return self.send_route(self.server.get_routes[url.path], urllib.parse.parse_qs(url.query))

        if url.path == "/exit":
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            print("bye", flush=True)
            self.server.page_is_done.set()
            return

        if url.path != "/log":
            return super().do_GET()

        ## print messages from the page's /log?m=... nicely (decoded and in gray)
        for message in urllib.parse.parse_qs(url.query, keep_blank_values=True).get("m", []):
            print(gray(f"[page] {message}"), flush=True)
        self.send_response(204)                        ## make the requester happy with nice 204 status code
        self.send_header("Cache-Control", "no-store")  ## no cache, if the sender page would want to send the same msg twice
        self.end_headers()

    ## the same headers as do_GET, but no body - and HEAD must not do anything, so /exit doesn't quit and /log doesn't print
    def do_HEAD(self):
        url = urllib.parse.urlsplit(self.path)

        if url.path in self.server.templates:
            return self.send_template(url.path, *self.server.templates[url.path], send_body=False)

        if url.path in self.server.json_routes:
            return self.send_json_route(self.server.json_routes[url.path], url.query, send_body=False)

        if url.path in self.server.get_routes:
            return self.send_route(self.server.get_routes[url.path], send_body=False)

        if url.path in ("/exit", "/log"):
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        return super().do_HEAD()  ## static files

    ## send the template file, with its {{TEMPLATE_...}} placeholders replaced by the values the launcher gave us
    ## (send_body=False for HEAD: we still fill it in, because Content-Length has to be the real length)
    def send_template(self, url_path, template_path, replacements, send_body=True):
        try:
            with open(os.path.join(self.directory, template_path.lstrip("/")), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            self.send_error(500, explain=f"can't read the template {template_path}, see the launcher's console")
            raise  ## so the traceback still shows up in the console (and the log file)
        missing = set(re.findall(PLACEHOLDER, text)) - replacements.keys()
        if missing:  ## stays in the file as it is, but tell the developer
            print(orange(f"no value for {', '.join(sorted(missing))} in the template {template_path}"), flush=True)
        body = re.sub(PLACEHOLDER, lambda match: str(replacements.get(match.group(), match.group())), text).encode()

        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(url_path))  ## like text/html for .html
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  ## the values can change between runs (like our IP)
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    ## answer with what the launcher's function returns, as JSON (see Server.add_json_route)
    ## (send_body=False for HEAD: then we don't call the function - it may change things and HEAD must not - so no Content-Length either)
    def send_json_route(self, function, query, send_body=True):
        try:
            body = json.dumps(function(urllib.parse.parse_qs(query))).encode() if send_body else b""
        except Exception:  ## the function crashed, or returned something that isn't JSON (like a set)
            self.send_error(500, explain=f"the launcher's function for {self.path} failed, see the launcher's console")
            raise  ## so the traceback still shows up in the console (and the log file)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if send_body:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  ## the answer can change any time
        self.end_headers()
        self.wfile.write(body)

    ## answer with what the launcher's handler(*args) returns (see Server.add_get_route and Server.add_post_route):
    ## None -> 204 with no body (like a progress ping), bytes -> 200 with those bytes as JSON
    ## (send_body=False for HEAD: like send_json_route, we don't call the handler, so 200 without Content-Length)
    def send_route(self, handler, *args, send_body=True):
        try:
            body = handler(*args) if send_body else b""
            if body is not None and not isinstance(body, bytes):
                raise TypeError(f"the launcher's function for {self.path} has to return bytes or None, not {type(body).__name__}")
        except Exception:  ## the handler crashed, or returned something we can't send (like a dict)
            self.send_error(500, explain=f"the launcher's function for {self.path} failed, see the launcher's console")
            raise  ## so the traceback still shows up in the console (and the log file)
        if body is None:
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")  ## so the page can send the same ping again
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if send_body:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  ## the answer can change any time
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)

        if url.path in self.server.post_routes:  ## the launcher's own POST URLs, like the page's final report
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            return self.send_route(self.server.post_routes[url.path], urllib.parse.parse_qs(url.query), body)

        if url.path != "/logs":
            return self.send_error(404)

        ## the TV sends one of its log files (like a crash log, its name in ?name=)
        ## it goes into this run's logs folder as a separate file, or into our log file between clear marks (see lib/logs.py)
        name = logs.safe_name(urllib.parse.parse_qs(url.query).get("name", ["log"])[0])  ## no newlines or other tricks in our log
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if logs.run_dir:
            path = os.path.relpath(logs.save_file(name, data), os.path.join(logs.run_dir, "..", ".."))  ## like logs/<run_name>/autoroot.log
            print(gray(f"[logs] the TV sent {name} ({len(data)} bytes), kept it as {path}"), flush=True)
        else:  ## printed first, so in the log file this line comes before the file
            print(gray(f"[logs] the TV sent {name} ({len(data)} bytes), added it to the log file"), flush=True)
            logs.save_file(name, data)
        self.send_response(204)
        self.end_headers()

    def log_request(self, code="-", size="-"):
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/log", "/logs"):  ## we already printed those nicely, so don't print them again
            return
        ## the page polls the launcher's own URLs every few seconds, and the launcher prints what matters itself
        if path in self.server.json_routes or path in self.server.get_routes or path in self.server.post_routes:
            return
        super().log_request(code, size)


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128
    allow_reuse_address = os.name != "nt"  ## handle windows weirdness

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.page_is_done = threading.Event()  ## the page asked us to quit (see /exit above), so the main thread can stop waiting
        self.templates = {}      ## URL path -> (template file, replacements), see add_template
        self.json_routes = {}    ## URL path -> function, see add_json_route
        self.get_routes = {}     ## URL path -> handler(query), see add_get_route
        self.post_routes = {}    ## URL path -> handler(query, body), see add_post_route
        self.get_callbacks = {}  ## URL path -> callback(), see notify_on_get

    ## answer GET url_path with JSON: function(query) returns the data, query = the URL's ?params, like {"step": ["2"]}
    ## like add_json_route("/status", lambda query: {"hello": "world"})
    ## you can call it any time, even after the server started
    def add_json_route(self, url_path, function):
        self.json_routes[url_path] = function

    ## answer GET url_path with what handler(query) returns, query = the URL's ?params, like {"rc": ["0"]}
    ## None -> 204 with no body (like a progress ping), bytes -> 200 with those bytes as JSON
    ## like add_get_route("/progress", lambda query: print(f"step {query['step'][0]}"))  (print returns None -> 204)
    ## you can call it any time, even after the server started
    def add_get_route(self, url_path, handler):
        self.get_routes[url_path] = handler

    ## answer POST url_path with what handler(query, body) returns, body = the bytes the page sent (like its final JSON report)
    ## None -> 204 with no body, bytes -> 200 with those bytes as JSON
    ## you can call it any time, even after the server started
    def add_post_route(self, url_path, handler):
        self.post_routes[url_path] = handler

    ## call callback() whenever url_path is fetched with GET (any URL, even a static file), then serve it as usual
    ## like notify_on_get("/index.html", page_loaded.set) - the page fetching itself proves it is on screen
    ## (not on HEAD, which must not do anything)
    def notify_on_get(self, url_path, callback):
        self.get_callbacks[url_path] = callback

    ## serve url_path from template_path (in webroot), with the placeholders replaced by the values in replacements
    ## like add_template("/assets/mypcip.html", "assets/mypcip-template.html", {"{{TEMPLATE_COMPUTERIP}}": "192.168.77.206"})
    ## you can call it any time, even after the server started (when you know the values)
    def add_template(self, url_path, template_path, replacements):
        for placeholder in replacements:
            if not re.fullmatch(PLACEHOLDER, placeholder):
                raise ValueError("template placeholders have to look like {{TEMPLATE_NAME}}, not " + placeholder)
        self.templates[url_path] = (template_path, replacements)


## serve the webroot folder on this port, answering the TV in a background thread from now on, so we never have to think about it again
## returns the server (wait on server.page_is_done), raises OSError if the port is already used
def start_server(webroot, port):
    ## directory= instead of os.chdir(webroot), so the rest of the script keeps its working folder
    server = Server(("", port), functools.partial(RequestHandler, directory=webroot))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
