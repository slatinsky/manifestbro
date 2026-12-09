## downloaders and other file helpers:
## private key files, downloading dependencies, checking that required files exist

import http.client, os, shutil, ssl, subprocess, sys, urllib.error, urllib.request

from .errors import LauncherError


## we couldn't download a file we need
class DownloadError(LauncherError):
    pass


## save a key file that only the current user can read (ssh refuses keys that other users can read ... and it is a secret anyway)
def write_private_file(path, data):
    with open(path, "wb") as f:
        f.write(data)
    if os.name == "nt":  ## windows: the file inherits the permissions of the folder, so remove them and allow only us
        subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}:F"],
                       stdout=subprocess.DEVNULL)
    else:
        os.chmod(path, 0o600)


## a hacky way to let windows update its trusted root certificate store.
## if we get certificate error on windows, we will call curl.exe which will as a side effect update the store, then we will redownload the real file with those updated certificates
def open_url(url):
    try:
        return urllib.request.urlopen(url, timeout=30)
    except urllib.error.URLError as error:
        if sys.platform != "win32" or not isinstance(error.reason, ssl.SSLCertVerificationError):
            raise
        if not shutil.which("curl.exe"):  ## windows older than 10 1803 has no curl.exe, so we can't fix it, show the certificate error
            raise
    subprocess.run(["curl.exe", "--head", "--location", "--silent", "--max-time", "30", url], stdout=subprocess.DEVNULL)
    ## new SSL context: an SSL context only knows the certificates that were there when it was created
    return urllib.request.urlopen(url, timeout=30, context=ssl.create_default_context())


## download the files we don't have yet, downloads = {"path/relative/to/base_dir": "url"}
## a bit of boilerplate, becase we would like to keep this code without external dependencies (requests)
def download_missing(base_dir, downloads):
    for rel_path, url in downloads.items():
        full_path = os.path.join(base_dir, *rel_path.split("/"))
        if os.path.isfile(full_path):
            continue  ## already downloaded
        print(f"downloading {rel_path} from {url}")
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        tmp_path = full_path + ".part"
        try:
            with open_url(url) as response:
                data = response.read()
            with open(tmp_path, "wb") as f:
                f.write(data)
            os.replace(tmp_path, full_path)  ## name the file without .part only after the download
        except (OSError, http.client.HTTPException) as error:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)  ## delete partial .part file on error
            raise DownloadError(f"could not download {rel_path} from {url}: {error}\ndownload it yourself and put it at {full_path}")


## which of these files (relative to base_dir) are missing?
def missing_files(base_dir, rel_paths):
    return [rel_path for rel_path in rel_paths if not os.path.isfile(os.path.join(base_dir, *rel_path.split("/")))]
