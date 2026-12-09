## every start of script saves logs like logs/launcher_2026-12-07_19-50-36.log
## it behaves like a tee command on linux - it prints to the console and also to the log file (without color codes)
## 
## we expect the file to be shared, so I remove devmode passphrase, so the users can share it
## I know that removing devmode passphrase from logs with regex is not ideal, but ... it works :D
##
## the logs tv sends are marked as `[page]`
##
## and when the TV sends us entrire log file, we save it to the same log file via `save_file()`, so users need to attach only one logfile into the bug report
##
## usage: from lib import logs -> logs.start(os.path.join(script_dir, "logs"))
##
## (currently unused) or one folder per run: logs.start(logs_dir, "2026-12-08_15-30-00_50000") -> logs/2026-12-08_15-30-00_50000/launcher.log,
## (currently unused) and the log files the TV sends us go next to it as separate files (see save_file), a bug report needs just this one folder

import os, re, sys, time

log_file = None  ## the log file of this run, once start() opened it
run_dir = None   ## the folder of this run, if start() got a run_name


## writes to the console and to the run's log file at the same time
class Tee:
    def __init__(self, original, log):
        self.original, self.log = original, log  ## one shared log handle for stdout and stderr: two handles would overwrite each other's writes

    def write(self, text):
        self.original.write(text)
        text = re.sub(r"\033\[[0-9;]*m", "", text)  ## the file gets the text without the color codes
        ## and without the devmode passphrase ("passphrase A1B2C3 unlocked ..." / "... does not match"), people attach logs to bug reports
        text = re.sub(r"(?<=passphrase ).+?(?= unlocked| does not match)", lambda match: "*" * len(match.group()), text)
        self.log.write(text)
        self.log.flush()

    def flush(self):
        self.original.flush()


## from now on, copy everything we print (stdout and stderr) into a new log file for this run
## with run_name, the log file is logs_dir/run_name/launcher.log (and that folder is run_dir)
## returns the path of that file
def start(logs_dir, run_name=None):
    global log_file, run_dir
    if run_name:
        run_dir = os.path.join(logs_dir, run_name)
        os.makedirs(run_dir, exist_ok=True)
        path = os.path.join(run_dir, "launcher.log")
    else:
        os.makedirs(logs_dir, exist_ok=True)
        path = os.path.join(logs_dir, f"launcher_{time.strftime('%Y-%m-%d_%H-%M-%S')}.log")
    log_file = open(path, "w", encoding="utf-8", errors="replace")
    sys.stdout, sys.stderr = Tee(sys.stdout, log_file), Tee(sys.stderr, log_file)
    return path


## put a whole file (like a log file the TV sent us) into the log file, between clear marks, without printing it to the console
def add_file(title, data):
    if not log_file:
        return  ## start() wasn't called, so there is no log file
    text = data.decode("utf-8", errors="replace")
    if not text.endswith("\n"):
        text += "\n"
    log_file.write(f"\n========== start of {title} ==========\n{text}========== end of {title} ==========\n\n")  ## one write, so other prints can't get in the middle
    log_file.flush()


## the name of a file the TV sent us, safe to use as a file name and in our log (no folders, no newlines or other tricks)
def safe_name(name):
    return re.sub(r"[^a-zA-Z0-9._-]", "_", name) or "log"


## keep a file the TV sent us (like a crash log): as a separate file in the run folder,
## or without a run folder, in the log file between clear marks (see add_file)
## returns the path of the new file (None when it went into the log file)
def save_file(name, data):
    name = safe_name(name)
    if not run_dir:
        add_file(f"{name} from the TV", data)
        return None
    ## never overwrite: the TV can send the same name twice, or a file called launcher.log (that's our log, still open)
    path = os.path.join(run_dir, name)
    base, extension = os.path.splitext(path)
    number = 1
    while os.path.exists(path):
        number += 1
        path = f"{base}_{number}{extension}"  ## like autoroot_2.log
    with open(path, "wb") as f:
        f.write(data)
    return path
