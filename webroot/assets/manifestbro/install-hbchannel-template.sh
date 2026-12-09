#!/bin/sh
# This runs as root on the TV (the manifest exploit makes the bus start us),
# installs the homebrew channel via autoroot.sh, and reports back to the
# launcher over http: first that we are root, then our exit code when done.
# The launcher fills SERVER in with its own address when it serves this file.
SERVER='{{TEMPLATE_SERVER}}'
{
  date
  id
  curl -s -m 10 "$SERVER/rooted?tv=1&uid=$(id -u)" >/dev/null 2>&1
  /bin/sh /media/internal/downloads/autoroot.sh
  rc=$?
  curl -s -m 10 "$SERVER/rooted?tv=1&uid=$(id -u)&rc=$rc" >/dev/null 2>&1
  echo "autoroot rc=$rc"
} > /tmp/manifestbro-install.log 2>&1
chmod 666 /tmp/manifestbro-install.log

# push the logs to the launcher's logs folder before we delete ourselves - we
# are the only one who can: the page has no file access and this flow has no
# ssh, so if we don't send them, nobody will
# (...nobody will bother telneting to the TV before reboot)
for log in /tmp/manifestbro-install.log /tmp/manifestbro-root.log; do
  curl -s -m 10 --data-binary @"$log" "$SERVER/logs?name=$(basename "$log")" >/dev/null 2>&1
done

# The payload files in the downloads dir did their job, and only we can delete
# them (the page has no file access and the computer has no ssh here), so remove
# all of them as the final act - ourselves included, which is safe because this
# script is short enough that the shell already read it whole. The page
# re-downloads fresh copies if it ever runs again.
rm -f /media/internal/downloads/install.manifest.json \
      /media/internal/downloads/install.service \
      /media/internal/downloads/install-hbchannel.sh \
      /media/internal/downloads/autoroot.sh \
      /media/internal/downloads/hbc.ipk \
      /media/internal/downloads/telnetd
