#!/bin/sh

# if we are here, we are root
# this file will be started by jsserver (see main.js)
#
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
} > /tmp/jsbro2-install.log 2>&1
chmod 666 /tmp/jsbro2-install.log

# push the logs to the launcher's logs folder before we delete ourselves - we
# are the only one who can: the page has no file access and this flow has no
# ssh, so if we don't send them, nobody will
# (...nobody will bother telneting to the TV before reboot)
# main.js (the fake service that started us) logs to jsbro2-service.log, and
# autoroot.sh to jsbro2-root.log
for log in /tmp/jsbro2-install.log /tmp/jsbro2-root.log /tmp/jsbro2-service.log; do
  curl -s -m 10 --data-binary @"$log" "$SERVER/logs?name=$(basename $log)" >/dev/null 2>&1
done

# The payload files in the downloads dir did their job, now it it time to say goodbye to them.
# you, files, did your job well and you now have to go, thats life.
# we also delete ourselves (main.js)
rm -f /media/internal/downloads/package.json \
      /media/internal/downloads/main.js \
      /media/internal/downloads/install-hbchannel.sh \
      /media/internal/downloads/autoroot.sh \
      /media/internal/downloads/hbc.ipk \
      /media/internal/downloads/telnetd
