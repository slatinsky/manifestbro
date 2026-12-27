## the manifestbro method: launch our page in the TV's own browser app (voiceweb
## or tinybrowser, whichever that webOS version has), the page does the rest.
##
## loaded by launcher.py when it picks this method (see launcher.py's Context)

import sys, threading

from lib import ssap
from lib.console import gray, red
from lib.tv import version_number


## this is our main method, so we will try this one first
## (we are not starting at 1, in case we will add better methods in the future)
PRIORITY = 300

## the files this method needs (the launcher checks them and fixes CRLF endings)
required_files = [
    "webroot/manifestbro.html",
    "webroot/assets/manifestbro/install-hbchannel-template.sh",
    "webroot/assets/manifestbro/install.manifest.json",
    "webroot/assets/manifestbro/install.service",
]


def supports(tv):
    if version_number(tv.webos) < (5, 3):  ## voiceweb is available at webos 5.3.0 and higher (jsbro2 covers webOS 4.7-5.2)
        return None
    if tv.webos == "7.6.0" and tv.firmware and version_number(tv.firmware) >= (4, 60, 92):
        return None    ## return as unsupported, flipperbro will be used instead
    return "continuing with manifestbro method"


def run(ctx):
    ## the installer script (running on the TV) reports to /rooted, and our
    ## page polls the same url to show the result on the TV screen.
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

    ## the installer script the page downloads gets our address filled in, so it
    ## can report back over http once it runs on the TV
    ctx.server.add_template("/assets/manifestbro/install-hbchannel.sh",
                            "assets/manifestbro/install-hbchannel-template.sh",
                            {"{{TEMPLATE_SERVER}}": f"http://{ctx.my_ip}:{ctx.local_port}"})
    ## the shared autoroot script, branded for this method (the folder in the url says the brand)
    ctx.server.add_template("/assets/manifestbro/autoroot.sh", "assets/autoroot-template.sh",
                            {"{{TEMPLATE_BRAND}}": "manifestbro"})

    ## voiceweb shows our page on webOS < 11.2, tinybrowser on 11.2 and newer
    page_url = f"http://{ctx.my_ip}:{ctx.local_port}/manifestbro.html"
    if version_number(ctx.tv.webos) < (11, 2):
        app = ctx.args.app or "com.webos.app.voiceweb"
        launch_param = ctx.args.param or "URL"
    else:
        app = ctx.args.app or "com.webos.app.tinybrowser"
        launch_param = ctx.args.param or "contentTarget"

    ## print a better msg if the tv is patched
    app_ids = ssap.app_ids(ctx.ws)
    # print(gray(app_ids))
    if not ctx.args.app:
        if app not in app_ids:
            print(red(f"this TV doesn't have {app}, which means that it is very likely patched. Block snu.lge.com domain to stop the updates and check back later for a new method. Trying anyway, but don't expect this to work. You will very likely get '500 Application error'"))
        else:
            print(f"{app} is installed, let's try it")

    ## relaunching a running app does not reload its page, so close it first
    ssap.close(ctx.ws, app)

    ## if the TV fetches from us, the connectivity back to our computer works
    ## if it doesn't happen in 10 seconds, it is a firewall or routing problem
    page_loaded = threading.Event()
    ctx.server.notify_on_get("/manifestbro.html", page_loaded.set)
    print(f"launching {app} -> {launch_param}:{page_url}")
    ssap.launch(ctx.ws, app, {launch_param: page_url})
    if not page_loaded.wait(10):
        sys.exit(red(f"{app} did not load {page_url} within 10 s\n"
                     f"the TV cannot connect back to this computer: open TCP port {ctx.local_port} in your "
                     f"firewall, and make sure no VPN sits between the TV and this computer\n"
                     "(or try to run this script on another computer or your phone, I recommend android + termux)"))

    print(f"opened {page_url} on the TV via {app}. CTRL+C to exit")

    ## the page calls /exit when the user is done, launcher.py waits for that
    return True
