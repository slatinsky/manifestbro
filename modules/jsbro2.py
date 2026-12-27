## the jsbro2 method
## compatibility: webOS 4.7-5.2 (for sure it won't work for versions less than webos 4.7)
##
## This is already well known and already patched method in the latest firmware, ported from slopbro project with my own take on it
## this brings more compatibility to webos versions that do not have voiceweb app yet (which was introduced in webos 5.3)
##
## our entrypoint app of choice for these webos versions is com.webos.app.acroverlay (LivePlus ACR overlay)
## the "black status screen" doesn't show on webos 5 for this app, it shows only on webos 4
## (the status will still be streamed to your terminal even if you don't see the status page, don't worry)
## 
##
## how it works TL;DR?
## com.webos.app.acroverlay has access to luna bridge, we download a fake service package via it and let jsserver run it as root

import sys, threading, time

from lib import ssap
from lib.console import orange, red
from lib.tv import version_number


## tried after manifestbro (PRIORITY 300) and before flipperbro (PRIORITY 600)
PRIORITY = 400

## the files this method needs (the launcher checks them and fixes CRLF endings)
required_files = [
    "webroot/jsbro2.html",
    "webroot/assets/jsbro2/install-hbchannel-template.sh",
    "webroot/assets/jsbro2/package.json",
    "webroot/assets/jsbro2/main.js",
]


## supports webOS 4.7-5.2 only
def supports(tv):
    version = version_number(tv.webos)
    if not (4, 7) <= version < (5, 3):
        return None
    return f"webOS {tv.webos} has no voiceweb for the manifestbro method, continuing with jsbro2 method"


def run(ctx):
    ## the installer script (running on the TV) reports to /rooted, and our work
    ## window polls the same url to show the result on the TV screen.
    ## ctx.root IS that report - launcher.py prints it in the environment block at the end

    def rooted(query):
        if "tv" in query:  ## the installer pings with ?tv=1, the page polls without it
            if "uid" in query:
                ## set rooted before uid, so a page poll landing between these two
                ## lines can never see the uid without the rooted answer with it
                if query["uid"][0] == "0" and not ctx.root["rooted"]:
                    ctx.root["rooted"] = True
                    print("ROOTED: the installer is running as root", flush=True)
                ctx.root["uid"] = query["uid"][0]
            if "rc" in query:
                ctx.root["rc"] = query["rc"][0]
                if query["rc"][0] == "0":
                    print("rooting complete - reboot the TV to keep root", flush=True)
                else:
                    print(red(f"rooting failed: the installer exited with code {query['rc'][0]} (the TV screen shows what went wrong)"), flush=True)
        return ctx.root

    ctx.server.add_json_route("/rooted", rooted)

    ## the page logs to /log, which lib/webserver.py prints as [page] lines inthe terminal

    ## the installer script the page downloads gets our address filled in, so it can report back over http once it runs on the TV
    ctx.server.add_template("/assets/jsbro2/install-hbchannel.sh",
                            "assets/jsbro2/install-hbchannel-template.sh",
                            {"{{TEMPLATE_SERVER}}": f"http://{ctx.my_ip}:{ctx.local_port}"})
    ## the shared autoroot script, branded for this method (the folder in the url says the brand)
    ctx.server.add_template("/assets/jsbro2/autoroot.sh", "assets/autoroot-template.sh",
                            {"{{TEMPLATE_BRAND}}": "jsbro2"})

    page_url = f"http://{ctx.my_ip}:{ctx.local_port}/jsbro2.html"
    app = ctx.args.app or "com.webos.app.acroverlay"
    launch_param = ctx.args.param or "contentTarget"

    ## print a better msg if the tv is patched
    ## But let's be real, these TVs are out of support, so they won't (hopefully) patch this
    app_ids = ssap.app_ids(ctx.ws)
    if not ctx.args.app:
        if app not in app_ids:
            print(red(f"this TV doesn't have {app}, which means that it is very likely patched. Block snu.lge.com domain to stop the updates and check back later for a new method. Trying anyway, but don't expect this to work. You will very likely get '500 Application error'"))
        else:
            print(f"{app} is installed, let's try it")

    ## relaunching a running app does not reload its page, so close it first
    ssap.close(ctx.ws, app)
    ssap.close(ctx.ws, app)  ## this is not an error, we HAVE TO call this twice to make sure it is closed from the previous attempt (idk why it is more reliable this way on these old webos versions, TODO)

    ## if the TV fetches from us, the connectivity back to our computer works
    ## if it doesn't happen in 10 seconds, it is a firewall or routing problem
    page_loaded = threading.Event()
    ctx.server.notify_on_get("/jsbro2.html", page_loaded.set)
    print(f"launching {app} -> {launch_param}:{page_url}")
    ssap.launch(ctx.ws, app, {launch_param: page_url})
    if not page_loaded.wait(10):
        if version_number(ctx.tv.webos) < (4, 7):
            sys.exit(red(f"{app} did not load {page_url} within 10 s\n"
                         "your webOS version is older than 4.7, where this method cannot work for sure"))
        sys.exit(red(f"{app} did not load {page_url} within 10 s\n"
                     f"the TV cannot connect back to this computer: open TCP port {ctx.local_port} in your "
                     f"firewall, and make sure no VPN sits between the TV and this computer\n"
                     "(or try to run this script on another computer or your phone, I recommend android + termux)"))

    ## a friendly message to webos 5 users that won's see status updates on their TV
    ## webos 4 users are unaffected, because they see the status page
    ## commented out, because I fell like that they still get enough updates in a timely manner
    ##
    # if not ctx.args.app and not ctx.args.param:
    #     if version_number(ctx.tv.webos) >= (5,):
    #         print(orange(f"your tv run webOS 5: the page on your TV very likely won't show any status updates, please do not do anything on your TV for one minute. You will see the progress updates here in this terminal"))
    #     else:
    #         pass
    #         # print(f"the status page should show on the TV if you were on live TV app before you started this. Please do not do anything on your TV for one minute. You will also see the progress here in this terminal")
    # print(f"opened {page_url} on the TV via {app}. CTRL+C to exit")

    ## wait for rooted status
    def watch_the_tv():
        deadline = time.monotonic() + 15 * 60
        while not ctx.server.page_is_done.wait(1):
            if ctx.root["rc"] is not None:
                if not ctx.server.page_is_done.wait(10):
                    print("the page did not say goodbye in time. Finishing anyway, because we should be done", flush=True)
                    ctx.server.page_is_done.set()
            elif time.monotonic() > deadline:
                print(orange("15 minutes without the installer reporting back - giving up. You should never see this message"), flush=True)
                ctx.server.page_is_done.set()

    threading.Thread(target=watch_the_tv, daemon=True).start()

    ## launcher.py waits for /exit: the page sends it when it is done, and the
    ## watcher above guarantees the wait ends even when the page's JS is dead
    return True
