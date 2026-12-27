# manifestbro + flipperbro + jsbro2

the bros save the day again

## prerequisites for manifestbro

- webos 5.3.0 to webos 11.2.0. For webos 7.6.0-1902 (firmware 04.60.92) use flipperbro.
- devmode NOT required
- windows, linux, mac, android or ios computer
- TV connected to the same local network as your computer

## prerequisites for flipperbro

- requires webos 7.6.0-1902 (firmware 04.60.92).
- setup [devmode](https://webostv.developer.lge.com/develop/getting-started/developer-mode-app) + enable keyserver in devmode app on the TV + keep devmode app open
- windows, linux, mac, android or ios computer
- TV connected to the same local network as your computer
- ssh command available on the system (should be already included on windows 10/11, mac, linux. If on android (termux) run `pkg install -y openssh` ).

## prerequisites for jsbro2

- webos 4.7.0 to webos 5.2.1 (for webos 5.3.0 and newer use manifestbro).
- devmode NOT required
- windows, linux, mac, android or ios computer
- TV connected to the same local network as your computer


## known patched firmware

04.56.80, 13.50.46, 13.51.20, 33.18.15, 33.31.90. If you are not sure if your TV is supported, just try it. Failed attempts will not break your TV. Do not update to latest firmware, your TV may be the next. The older firmware you have, the higher the chances you will be able to root it in the future.

After finishing the setup, enabling "Block system updates" setting in homebrew channel is highly recommended. No one knows what the new updates will bring and firmware downgrades are not that easy.

I want to tell you one very important thing: if you find a way to root known patched firmware, nice job. But please don't release any details publicly. It ruins it for everyone.


## usage (windows)

find the green `code` button here on github -> press `download zip` + unzip the archive.

then run `launcher-windows.bat` and then accept a pairing prompt on your TV. The script will select the correct bro for your TV.

If you have python 3.8+ installed on the system, it will use your system python, else it will download portable python from the official python.org site. It will also open the incoming 50000/TCP firewall rule for you while the script runs and will clean it up afterwards (that is why the bat script will ask you for admin access).


## usage (android)

install termux from f-droid and not from google play store, then

```bash
pkg install -y python git openssh   # openssh is needed only for flipperbro
git clone https://github.com/slatinsky/manifestbro.git
cd manifestbro
python3 launcher.py
```

then accept a pairing prompt on your TV. The script will select the correct bro for your TV.

## usage (linux, mac)

install python3 and git using your system package manager, then

```bash
git clone https://github.com/slatinsky/manifestbro.git
cd manifestbro
python3 launcher.py
```

then accept a pairing prompt on your TV. Don't forget to allow incoming 50000/TCP if you use firewall. The script will select the correct bro for your TV.


## usage (iOS)

you can use [a-Shell](https://apps.apple.com/us/app/a-shell/id1473805438) app (it should already have git (lg2), python3 and ssh client preinstalled). I don't use iOS myself, but something like this should work:

```bash
lg2 clone https://github.com/slatinsky/manifestbro.git manifestbro
cd manifestbro
python3 launcher.py
```

## logs

the script will put logs into `logs/` folder, useful for bug reports. Please do not leave out OTA ID from your issues if possible.


## how it works

the script automatically finds your TV on your local network via SSDP, connects to it via SSAP, elevates to root and installs homebrew channel.

if any autodetection fails, you can override it with cli params like in this example:
```bash
python3 launcher.py --local-ip 192.168.77.167 --local-port 50000 --tv-ip 192.168.77.113
```

## license

GNU AGPL v3.0 - see [LICENSE](LICENSE).

If you fork or redistribute this project, please give it a different name and branding so users don't confuse it with the original.
