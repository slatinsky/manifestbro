## the flipperbro method: for webOS 7.6.0 TVs with firmware 04.60.92 and newer,
## which patched the manifestbro method.
##
## high level overview:
## We race jsserver: the race page keeps asking jsserver
## to run the service behind a symlink that a native flipper
## process flips between the real devmode service and our payload. When jsserver
## looks at the symlink at just the right moment, it runs our service.js as
## root, which then starts autoroot.sh which installs the homebrew channel and
## persists root.
##
## loaded by launcher.py when it picks this method (see launcher.py's Context)

import json, sys, threading, time, urllib.parse

from lib import devmode, ssap
from lib.console import gray, red
from lib.devmode import DevmodeError
from lib.tv import version_number

## executed after manifestbro (PRIORITY 300) module 
PRIORITY = 600

## flipperbro requires compiled flipper binary
## compiling for different arch is not that easy, so we provide pre-compiled binary
## the build is provably built from flipper.c by github provenance if you want to check it
## also precompiled binary should allow you to run flipperbro in a-Shell app on iOS :)
downloads = {
    "webroot/assets/flipperbro/flipper": "https://github.com/slatinsky/manifestbro/releases/latest/download/flipper",
}

## the files this method needs (the launcher checks them and fixes CRLF endings)
required_files = [
    "webroot/flipperbro.html",
    "webroot/assets/flipperbro/flipper",
    "webroot/assets/flipperbro/race-service-template.js",
    "webroot/assets/flipperbro/run-autoroot.sh",
    "webroot/assets/flipperbro/stage.sh",
]


## pick flipperbro only for webos 7.6.0 and firmware 04.60.92+, there are much easier methods for other FWs
def supports(tv):
    if tv.webos != "7.6.0" or not tv.firmware or version_number(tv.firmware) < (4, 60, 92):
        return None
    return f"firmware {tv.firmware} patched the manifestbro method, continuing with flipperbro method"


def run(ctx):
    if not ctx.tv.devmode:
        sys.exit(red("turn on 'Dev Mode status' in the devmode app on the TV, then run this again"))
    ## the staging needs devmode ssh, ask for the passphrase and connect
    if not (devmode.is_ssh_available(ctx.client) and devmode.login(ctx.tv, ctx.args.passphrase)):  ## --passphrase from the command line (if set)
        sys.exit(red("the race needs devmode ssh, which did not work (see the messages above)"))
    ## the TV info it prints helps us A LOT when someone tells us "your app doesn't work"
    info_request = json.dumps({"keys": ["modelName", "otaId", "firmwareVersion", "sdkVersion"]})
    tv_info = json.loads(devmode.run_on_tv(ctx.tv, f"/usr/bin/luna-send-pub -n 1 luna://com.webos.service.tv.systemproperty/getSystemInfo '{info_request}'") or "{}")
    print(f"the TV {ctx.tv.ip} is {tv_info.get('modelName')} (otaId {tv_info.get('otaId')}, "
        f"firmware {tv_info.get('firmwareVersion')}, sdkVersion {tv_info.get('sdkVersion')})")

    app = ctx.args.app or "com.webos.app.adoverlayex"  ## adoverlayex is a nice app (we <3 adoverlayex; we hate ads) that has perms to call jsserver, it will host our race html page
    launch_param = ctx.args.param or "interactiveUrl"
    base = f"/tmp/flipperbro-race-{int(time.time())}"  ## each attempt HAS TO BE a unique dir to bust cache in jsserver
    server = f"http://{ctx.my_ip}:{ctx.local_port}"

    ## state shared between the race and the http endpoints it talks to
    state = {"stop": False, "final": None, "page_loaded": False, "staged": False,
             "won": threading.Event(), "autoroot_rc": "", "done": threading.Event(),
             "message": None, "lock": threading.Lock()}

    ## show a progress line on the race page (it polls /status for the newest message)
    def tell_page(message):
        with state["lock"]:
            state["message"] = message

    ## the race endpoints: the payload and the race page talk to them
    ## (see lib/webserver.py for what the route handlers return)

    def page_loaded():  ## the race page fetching itself proves it is on screen
        with state["lock"]:
            state["page_loaded"] = True

    def won_ping(query):  ## the race payload runs as root on the TV - this ping means it just won
        state["won"].set()
        ctx.root["rooted"] = True  ## for the environment block (launcher.py prints it at the end)
        return None  ## a 204 answer is enough

    def done_ping(query):  ## run-autoroot.sh pings autoroot's exit code here the moment autoroot.sh finishes
        state["autoroot_rc"] = query.get("rc", [""])[0]
        ctx.root["rc"] = state["autoroot_rc"]  ## for the environment block
        state["done"].set()
        return None

    def status(query):  ## the race page asks what to do (and what to tell the user)
        with state["lock"]:
            return {"stop": state["stop"], "message": state["message"], "staged": state["staged"]}

    def report(query, body):  ## the race page posts its final report when it gives up (after 1000 attempts)
        report = json.loads(body)
        with state["lock"]:
            state["final"] = report
        print(gray(f"[page] race finished: {report.get('finishReason')} {json.dumps(report.get('resultCounts', {}), sort_keys=True)}"), flush=True)
        return b"{}"

    ctx.server.notify_on_get("/flipperbro.html", page_loaded)
    ctx.server.add_get_route("/won", won_ping)
    ctx.server.add_get_route("/done", done_ping)
    ctx.server.add_json_route("/status", status)
    ctx.server.add_post_route("/report", report)
    ## the shared autoroot script, branded for this method (the folder in the url says the brand)
    ctx.server.add_template("/assets/flipperbro/autoroot.sh", "assets/autoroot-template.sh",
                            {"{{TEMPLATE_BRAND}}": "flipperbro"})

    ## is the race page on screen yet? (it is once it asks our server for itself)
    def wait_for_page(seconds):
        deadline = time.time() + seconds
        while time.time() < deadline:
            with state["lock"]:
                if state["page_loaded"]:
                    return True
            time.sleep(0.2)
        with state["lock"]:
            return state["page_loaded"]

    try:
        ## adoverlayex may be already running from the last attempt, and relaunching it
        ## would not recreate its window - so first close it. After closing it, the TV
        ## has no problems to launch a new adoverlayex immediately
        print(f"closing {app} (if it is still running)")
        ssap.close(ctx.ws, app)

        ## we don't need the race page up at this stage yet (while we will be staging the symlinks),
        ## but it is just user friendly to show something while we are setting things up
        ##
        ## the page will at first show info that the computer is preparing the race and waits for our go-ahead
        ## the race page gets it's status from /status enpoint hosted
        ## (everything else the page needs to know is already in its launch url or written inside the page)
        page = f"{server}/flipperbro.html?" + urllib.parse.urlencode({"base": base})
        print(f"launching the race page in {app} -> {launch_param}:{page}")
        ssap.launch(ctx.ws, app, {launch_param: page})

        ## if the TV fetches from us, the connectivity back to our computer works
        ## if it doesn't happen in 10 seconds, it is a firewall or routing problem
        if not wait_for_page(10):
            ssap.close(ctx.ws, app)
            sys.exit(red(f"{app} did not load {page} within 10 s\n"
                         f"the TV cannot connect back to this computer: open TCP port {ctx.local_port} in your "
                         f"firewall, and make sure no VPN sits between the TV and this computer\n"
                         "(or try to run this script on another computer or your phone, I recommend android + termux)"))

        ## stage the race on the TV: stage.sh curls all the race files from our own
        ## http server (the TV has curl cmd available)

        ## the stage script itself puts its directory into service.js and starts the flipper, which prints
        ## READY once it preallocated every race symlink.
        ## The race directory is where stage.sh lives, so it already knows the path to race dir
        print("staging the race files on the TV")
        out = devmode.run_on_tv(ctx.tv, f"mkdir -p {base} && "
                             f"curl -sS -f -o {base}/stage.sh {server}/assets/flipperbro/stage.sh 2>&1 && "
                             f"sh {base}/stage.sh {server} 2>&1",
                                give_up_after=300).strip()
        if not out.endswith("READY"):
            sys.exit(red(f"could not stage the race on the TV:\n{out}"))
        print(f"the flipper is ready in {base}")
        with state["lock"]:
            state["staged"] = True  ## the race page sees this in /status and starts racing

        ## watch the race: the payload pings our /won endpoint the very moment it runs as
        ## root, and the race page posts to /report endpoint when it gives up (after 1000 atempts).
        ##
        ## We know for sure that the TV has the required connectivity at this step, because at the stage step above, the TV just downloaded all our race assets
        ## so it that didn't fail, other requests won't fail either.
        ##
        ## the deadline part is only covering the (unlikely) case when the TV goes away (for example if you run the script in termux and you lose wifi connectivity).
        print("racing jsserver ...")
        deadline = time.time() + 300
        while not state["won"].wait(2):
            if state["final"] or time.time() > deadline:
                reason = (state["final"] or {}).get("finishReason", "timed out")
                sys.exit(red(f"the race did not get root ({reason})"))
        print("ROOT CONFIRMED: the payload ran as root")
        with state["lock"]:
            state["stop"] = True  ## tell the race page it can stop now
        tell_page("installing the homebrew channel - do not turn the TV off (timeout 5 minutes)")

        ## the payload started autoroot.sh (the elevated homebrew channel installer);
        ## its wrapper pings our /done endpoint the moment it finishes (0 = the homebrew channel is installed and root survives a reboot)
        state["done"].clear()  ## an autoroot left over from a previous run must not answer for ours
        print("waiting for autoroot.sh (it installs the homebrew channel, that takes a while)")
        if not state["done"].wait(300):  ## 5 minutes - the number the page just told the user
            sys.exit(red("autoroot.sh did not finish in 5 minutes:\n"
                         + devmode.run_on_tv(ctx.tv, f"tail -c 5000 {base}/autoroot.log")))
        with state["lock"]:
            code = state["autoroot_rc"]
        if code != "0":
            tell_page("the homebrew channel install failed - see the computer's output")
            time.sleep(3)  ## give the page a moment to fetch this last message before we go
            sys.exit(red(f"root obtained, but autoroot.sh exited {code}:\n"
                         + devmode.run_on_tv(ctx.tv, f"tail -c 5000 {base}/autoroot.log")))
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
        ## raises DevmodeError when ssh is gone or stuck - so ignore that.
        try:
            devmode.run_on_tv(ctx.tv, f"touch {base}/stop.flag; sleep 1; [ -f {base}/helper.pid ] && kill $(cat {base}/helper.pid) 2>/dev/null; "
                            f"for f in {base}/autoroot.log {base}/root.log {base}/helper.log /tmp/flipperbro-root.log; do "
                            f"[ -f $f ] && curl -s -m 5 --data-binary @$f {server}/logs?name=$(basename $f) >/dev/null 2>&1; done; "
                            f"rm -rf {base}", give_up_after=60)
        except DevmodeError:
            pass

    ## the race page has no "done" button (no /exit call), so the launcher can quit on its own
    return False
