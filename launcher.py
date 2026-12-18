#!/usr/bin/env python3

## Launch a website on your webos TV using tinybrowser, the easy way
##
## store your webpage in folder named "webroot" next to this script
## (and keep the "lib" and "modules" folders next to it too: lib is the reusable
##  framework, modules has one script per method that does the actual work)
##
## Needs Python 3.8+
##
## Usage: python3 launcher.py [--local-ip 192.168.77.167] [--local-port 50000] [--tv-ip 192.168.77.113] [--passphrase A1B2C3] [--method auto] [--app com.webos.app.voiceweb] [--param URL] [--download-only]
##
## Help:
## python3 launcher.py --help
##
## made by Slada

import argparse, atexit, dataclasses, glob, importlib, os, sys, time

## our own modules from the lib folder next to this script
## (the portable python from launcher-windows.bat doesn't look for modules next to the script, so we add this folder ourselves)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import discovery, firewall, logs, ssap
from lib.client import check_client
from lib.console import orange, red, setup_terminal
from lib.errors import LauncherError
from lib.files import download_missing, missing_files, write_private_file
from lib.tv import check_tv, choose_tv
from lib.webserver import start_server

local_port = 50000             # port which the TV will use to connect back (change using --local-port 50000 param)

## every method needs these dependencies
## note that modules (modules/*.py) can add new downloads to this dict at startup
## (we download everything at startup, so the script can be used fully offline later)
downloads = {
    "webroot/assets/telnetd": "https://raw.githubusercontent.com/webosbrew/webos-homebrew-channel/main/services/bin/telnetd",
    "webroot/assets/hbc.ipk": "https://github.com/webosbrew/webos-homebrew-channel/releases/download/v0.8.0/org.webosbrew.hbchannel_0.8.0_all.ipk",
}

## check that we have all these shared required files
## (modules/*.py) add their own assets to this list at startup
required_files = [
    "webroot/assets/hbc.ipk",
    "webroot/assets/telnetd",
    "webroot/assets/autoroot-template.sh",
]

script_dir = os.path.dirname(os.path.abspath(__file__))
webroot = os.path.join(script_dir, "webroot")


## what a module script (modules/*.py) gets from us: everything it needs to do its job
@dataclasses.dataclass
class Context:
    ws: object         ## the open SSAP connection (lib.ssap.WebSocket)
    tv: object          ## the TV (lib.tv.TV), with webos, firmware and region filled in
    server: object      ## our webserver (lib.webserver.Server) - the module registers its routes on it
    my_ip: str          ## our IP which the TV connects back to
    local_port: int     ## the port the TV connects back to
    args: object        ## the command line arguments (argparse.Namespace)
    script_dir: str     ## where launcher.py (and webroot/) lives
    client: object      ## the computer we run on (lib.client.Client), collected once at startup
    ## what the method achieved on the TV: the module updates it as its installer
    ## reports back (rooted = it runs as root, uid = what it reported, rc = its
    ## exit code once finished), and the environment block prints it at the end
    root: dict = dataclasses.field(default_factory=lambda: {"rooted": False, "uid": None, "rc": None})


## the command line params exactly as the user typed them (for a bug report)
## passphrase is masked
def used_params():
    masked = []
    for word in sys.argv[1:]:
        if masked and masked[-1] == "--passphrase":
            masked.append("*" * len(word))             ## the value after a separated --passphrase
        elif word.startswith("--passphrase="):
            masked.append("--passphrase=" + "*" * len(word.partition("=")[2]))  ## the --passphrase=value form
        else:
            masked.append(word)
    return " ".join(masked) or "(none set)"


## the last thing every run prints (talk_to_tv registers it with atexit): a bug
## report is just this log file, so it should end with everything we know
def print_environment(ctx, otaid, module_name):
    print("\n=== environment ===")
    print(f"TV: {ctx.tv}")
    if otaid:
        print(f"OTA_ID: {otaid}")
    if ctx.tv.region:
        print(f"region: {ctx.tv.region}, country: {ctx.tv.country}, LG Services Country: {ctx.tv.service_country}")
    print(f"method: {module_name}, cli params: {used_params()}")
    print(f"computer: {ctx.client}, IP {ctx.my_ip}, port {ctx.local_port}")
    ## what the method achieved (the module returns the status in ctx.root)
    if ctx.root["rooted"] and ctx.root["rc"] == "0":
        print("got root?: yes")
    elif ctx.root["rooted"]:
        detail = f"the install failed (exit code {ctx.root['rc']})" if ctx.root["rc"] else "the install did not finish"
        print(f"got root?: yes, but {detail}")
    else:
        print("got root?: no")
    print(f"full log file: {os.path.relpath(logs.log_file.name, script_dir)}")
    print("=== environment ===")



## the idea is that this launcher.py and it's shared libraries (lib/*.py) are
## just a framework for writing different methods
##
## the methods are plug-ins: every modules/*.py script declares 
## - which TVs it can root (supports)
## - what it needs
##   - PRIORITY                  = in which order it is executed, the modules with lower priority are tried first
##   - required_files, downloads = new method only files
##
## these modules do the actual work, the launcher itself knows
## nothing about the them - it just loads whatever it finds in that folder,
##
## IMPORTANT - do not run untrusted modules from people you don't trust, always check their code! These modules are not sandboxed
def discover_modules():
    modules = {}
    for path in sorted(glob.glob(os.path.join(script_dir, "modules", "*.py"))):
        name = os.path.basename(path)[:-3]
        if name.startswith("_"):
            continue  ## __init__.py and other helpers are not methods
        try:
            modules[name] = importlib.import_module(f"modules.{name}")
        except Exception as error:
            ## a module for a newer launcher/lib can fail to load (we can and will break the compatibility in the future)
            ## (a missing lib function, ...) - just print a warning and continue loading other modules, the other methods still work
            print(orange(f"could not load the {name} method: {error}\n"
                          "  (maybe you are running outdated version of the launcher?)"))
    return modules


## one whole conversation with the TV over SSAP: connect, pair, read the
## versions, and end with the right method on the case (a module script from
## modules/). Everything the TV can hang up on lives in here, so the retry
## loop can always start over with a fresh connection.
## (workaround for the com.webos.service.secondscreen.gateway crash -> we catch it and try again)
## returns what the module returned: True = wait for the page's /exit, False = quit right away
def talk_to_tv(server, tv, my_ip, args, client, modules):
    print(f"connecting to the TV {tv.ip} over SSAP (wss://{tv.ip}:3001)")
    with ssap.WebSocket(tv.ip) as ws:
        tv.webos = ssap.hello(ws)
        print(f"the TV runs webOS {tv.webos}")

        saved_key = open(tv.ssap_key_path).read().strip() if os.path.exists(tv.ssap_key_path) else None
        client_key = ssap.register(ws, saved_key)
        print("ssap registered")
        if client_key and client_key != saved_key:
            write_private_file(tv.ssap_key_path, client_key.encode())
            print(f"saved the SSAP key as {os.path.basename(tv.ssap_key_path)} for next time")

        tv.firmware = ssap.firmware_version(ws)

        if tv.firmware:
            print(f"the TV runs firmware {tv.firmware}")
        otaid = ssap.ota_id(ws)
        if otaid:
            print(f"the TV's OTA ID is {otaid}")
        if tv.webos is None:
            sys.exit("could not detect the webOS version")

        tv.region, tv.country, tv.service_country = ssap.region(ws)
        print(f"the TV is made for region {tv.region}, country is set to {tv.country}, LG Services Country to {tv.service_country}")

        ## NOW we have enough info to pick the method
        if args.method != "auto":
            print(f'you have used "--method {args.method}" - forcing the use of {args.method} method')
            module_name = args.method
        else:
            ## ask every method, in PRIORITY order, if it supports this TV -
            ## the first yes wins, and the message it answers with says why it was picked
            for module_name in sorted(modules, key=lambda name: modules[name].PRIORITY):
                why = modules[module_name].supports(tv)
                if why:
                    print(why)
                    break
            else:
                sys.exit(red(f"none of our methods ({', '.join(sorted(modules))}) can root this TV "
                             f"(webOS {tv.webos}, firmware {tv.firmware or 'unknown'}). "
                             "Don't update and check back later, you may be able to root in the future if you block updates right now ;). (Block domain snu.lge.com)"))

        ## the module script does the actual work, we hand it everything it needs
        ## (ctx also feeds the environment block below, so build it before registering)
        ctx = Context(ws=ws, tv=tv, server=server, my_ip=my_ip, local_port=args.local_port,
                      args=args, script_dir=script_dir, client=client)

        ## whatever way the run ends (a failed method, CTRL+C, or success), the
        ## last thing printed is the environment block - unregister first, so a retry
        ## in the 3-attempt loop does not register a second copy
        atexit.unregister(print_environment)
        atexit.register(print_environment, ctx, otaid, module_name)

        module = importlib.import_module(f"modules.{module_name}")
        return module.run(ctx)


def main():
    setup_terminal()

    ## load modules from modules/*.py
    ## broken modules are skipped (and ignored) with an orange warning printed
    modules = discover_modules()

    ## collect env info about the computer for bug reports
    ## `print_environment` shows it at script exit
    client = check_client()

    ## optional command line params. Nothing set = find the TV via SSDP
    parser = argparse.ArgumentParser(description="Launch a website on your webos TV using tinybrowser, the easy way")
    parser.add_argument("--local-ip", help="IP of this computer which the TV will use to connect back (default: autodetect)")
    parser.add_argument("--local-port", type=int, default=local_port, help=f"port which the TV will use to connect back (default: {local_port})")
    parser.add_argument("--tv-ip", help="IP of your TV (default: finds TVs via SSDP and lets you pick one)")
    parser.add_argument("--passphrase", help="passphrase from the Developer Mode app on the TV, to connect via devmode (default: asks for it if needed)")
    parser.add_argument("--method", choices=("auto",) + tuple(sorted(modules)), default="auto",
                        help="method to use (default: auto - picks the best one for your TV)")
    parser.add_argument("--app", metavar="APP", help="(advanced users) app to display our html")
    parser.add_argument("--param", metavar="PARAM", help="(advanced users) launch param to launch our app")
    parser.add_argument("--download-only", action="store_true", help="download all assets and exit, good for offline use later")
    args = parser.parse_args()
    if not 0 < args.local_port < 65536:
        parser.error(f"--local-port must be between 1 and 65535, not {args.local_port}")

    ## everything we print from now on also goes to logs/launcher_<date>_<time>.log,
    ## and the TV pushes its own log files into it too - so a bug report needs just this one file
    log_path = logs.start(os.path.join(script_dir, "logs"))
    print(f"keeping the log of this run in {os.path.relpath(log_path, script_dir)}")

    ## every method can define its own downloads and files it needs
    for name in sorted(modules):
        downloads.update(getattr(modules[name], "downloads", {}))
        required_files.extend(modules[name].required_files)

    ## download hbc.ipk, telnetd and whatever the methods needs, then make sure no required file is missing
    download_missing(script_dir, downloads)
    missing = missing_files(script_dir, required_files)
    if missing:
        sys.exit("these required files are missing:\n  " + "\n  ".join(missing) +
                 "\nput your webpage at webroot/manifestbro.html, and keep the webroot/assets files next to it.")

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

    ## --download-only param
    if args.download_only:
        print("all assets are downloaded, the script is ready for offline use")
        return

    ## static fileserver (serving from webroot folder next to this python file)
    try:
        server = start_server(webroot, args.local_port)
    except OSError as error:
        ## tell the user nicely that the port is already taken in this castle
        sys.exit(f"port {args.local_port} is already used by another program: {error}\n"
                 f"pick another one with --local-port and allow it in the firewall if you use one. Or close the program that listens on {args.local_port} ")

    ## search for tvs with SSDP (if --tv-ip is not set)
    if args.tv_ip:
        print(f"using TV IP {args.tv_ip} from the command line, skipping SSDP discovery")
        tv = check_tv(args.tv_ip)
        print(f"TV: {tv}")
    else:
        print("discovering TVs via SSDP")
        found_tvs = discovery.find_tvs()
        if os.name == "nt":
            print(orange(f"after selecting your TV, you will be asked to grant admin access to open required port {args.local_port}/TCP in you windows firewall, so your TV can connect back to your computer"))
        else:
            print(orange(f"don't forget to open {args.local_port}/TCP port in your firewall settings, so your TV can connect back to your computer"))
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
        try:
            my_ip = discovery.local_ip_for(tv.ip)
        except OSError as error:  ## no route to the TV at all (vpn swallowing its subnet, TV on another network, ...)
            sys.exit(f"could not find my IP for talking to the TV {tv.ip}: {error}\n"
                     "pass it with --local-ip and run again")
        print(f"my IP to connect to {tv.ip} is {my_ip}")

    ## let the TV through the Windows firewall to our port (lib/firewall.py removes the rule again when we exit)
    if not firewall.open_ports(tcp_ports=[args.local_port], allow_from=tv.ip, rule_name="manifestbro"):
        print(orange(f"no admin rights, so the firewall rule was not added. If the TV can't load the page, allow incoming TCP port {args.local_port} in your firewall"))

    ## TL;DR com.webos.service.secondscreen.gateway can die on older webos. The fix is to just retry, it always works the second time
    ##
    ## long version:
    ## the SSAP service is spawned per connection (xinetd owns port 3001), so a hangup
    ## kills only our one connection and the next one talks to a fresh instance -
    ## secondscreen.gateway on freshly factory reseted 04.60.92 TVs crashes on the very first launch of the race page and the connection after that works correctly)
    for attempt in range(1, 4): ## these are actually only 3 attempts
        try:
            wait_for_page = talk_to_tv(server, tv, my_ip, args, client, modules)
            break  ## the method is on the case, the run continues below the loop
        except OSError as error:  ## the pairing prompt was not accepted in time, the tv hung up or went to sleep mid-talk, ...
            if attempt == 3:
                sys.exit(f"could not talk to the TV {tv.ip} in 3 attempts: {error}\n"
                         "run this again - if the TV shows a pairing prompt, accept it")
            print(orange(f"the TV hung up mid-talk ({error}), connecting again (attempt {attempt + 1} of 3)"))
            time.sleep(2)  ## give the TV a moment before we knock again
        except KeyboardInterrupt:
            sys.exit("\ncancelled, bye")

    if wait_for_page:
        try:
            ## the background thread does all the work now, we are just waiting here until the page says it is done
            while not server.page_is_done.wait(0.5):
                pass
        except KeyboardInterrupt:
            print("\nbye")


if __name__ == "__main__":
    try:
        main()
    except LauncherError as error:  ## something in lib went wrong in a way we can explain, so print the message instead of a traceback
        sys.exit(str(error))
