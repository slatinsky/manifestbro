## colors for the terminal output (ANSI escape codes)

import os, sys


## call once at startup, before printing anything, to fix colors in old windows cmd.exe
def setup_terminal():
    ## handle windows weirdness with ANSI colors
    if os.name == "nt":
        os.system("")  ## turns on ANSI colors in cmd.exe
    sys.stdout.reconfigure(errors="replace")  ## print "?" instead of crashing on characters the terminal can't show

## colored prints:
def gray(text):
    return f"\033[90m{text}\033[0m"

def orange(text):
    return f"\033[38;5;208m{text}\033[0m"

def red(text):
    return f"\033[31m{text}\033[0m"
