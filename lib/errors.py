## in case of emergency the scripts in lib helper library raise this error, the responsibility to handle the error is on launcher.py. It can:
## print the message and quit (that's what it does now), or carry on without that feature
##
## each module has its own subclass (ssap.SSAPError, devmode.DevmodeError, files.DownloadError, tv.TVError)
class LauncherError(Exception):
    pass
