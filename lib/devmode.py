## devmode SSH: get the locked key from the key server (port 9991), log in to the TV as prisoner (port 9922) and run commands / upload files
## usage: from lib import devmode -> devmode.login(tv), devmode.run_on_tv(tv, "uname -a")

import http.client, os, shlex, shutil, subprocess, sys, urllib.request

from .console import gray, orange
from .errors import LauncherError
from .files import write_private_file


## ssh couldn't do what we asked / the user gave up typing the passphrase
class DevmodeError(LauncherError):
    pass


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


## if "key server" is turned on in the devmode app, the TV returns locked rsa key (unlockable the passphrase shown in the devmode app)
## returns the locked key, or None if the key server is off
def fetch_locked_key(ip):
    try:
        with urllib.request.urlopen(f"http://{ip}:9991/webos_rsa", timeout=2) as response:
            key = response.read()
    except (OSError, http.client.HTTPException):  ## HTTPException = the TV answered something that is not HTTP
        return None
    return key if b"PRIVATE KEY" in key else None  ## something else listens on 9991, not the key server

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

## make sure we have a working devmode key: the one saved next to launcher.py from last time,
## or else the one from the key server, unlocked with the passphrase (and saved for next time)
## returns True if we can run commands on the TV with run_on_tv
def login(tv, passphrase=None):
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
                raise DevmodeError("\nno passphrase entered, bye")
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
        raise DevmodeError(f"the TV {tv.ip} did not finish our command in {give_up_after} s, giving up: {command}")

    ## 255 = ssh itself gave up (not our command), raise a better error instead of returning an empty answer
    if ssh.returncode == 255:
        raise DevmodeError(f"ssh could not talk to the TV {tv.ip}: {ssh.stderr.read().decode().strip()}")
    return ssh.stdout.read().decode()

## upload a file to the TV: we pipe it into "cat" on the TV over the same ssh connection as run_on_tv
## (scp can't work, because the TV has neither scp nor sftp-server)
## prisoner can write into /media/developer/temp, but not into /tmp or its home folder (seen on webOS 11.2)
def ssh_upload_file(tv, local_path, remote_path, give_up_after=300):
    with open(local_path, "rb") as file:  ## ssh reads the file directly, so even big files don't fill up our memory
        try:
            ssh = subprocess.run(ssh_command(tv, f"cat > {shlex.quote(remote_path)}"), stdin=file,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=give_up_after)
        except subprocess.TimeoutExpired:
            raise DevmodeError(f"uploading {local_path} to the TV {tv.ip} did not finish in {give_up_after} s, giving up")

    ## not 0 = ssh gave up (255), or the TV couldn't write the file (no space left, folder doesn't exist, no permission)
    if ssh.returncode != 0:
        raise DevmodeError(f"could not upload {local_path} to the TV {tv.ip} as {remote_path}: {ssh.stderr.decode().strip()}")
