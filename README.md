# manifestbro + flipperbro

the bros save the day again


## prerequisites for manifestbro

- webos 5.3.0 to webos 11.2.0. For webos 7.6.0-1902 (firmware 04.60.92) use flipperbro.
- devmode NOT required
- windows, linux, mac or android computer
- TV connected to the same local network as your computer
- the script automatically selects the correct method

## prerequisites for flipperbro

- requires webos 7.6.0-1902 (firmware 04.60.92).
- setup [devmode](https://webostv.developer.lge.com/develop/getting-started/developer-mode-app) + enable keyserver in devmode app on the TV + keep devmode app open
- windows, linux, mac or android computer
- TV connected to the same local network as your computer
- ssh command available on the system (should be already included on windows 10/11, mac, linux. If on android (termux) run `pkg install -y openssh` ).
- the script automatically selects the correct method

## known patched firmware

33.31.90, 33.18.15. I suggest not updating to those. 04.56.80 is also very likely patched.


## usage (windows)

find the green `code` button here on github -> press `download zip` + unzip the archive.

then run `manifestbro-windows.bat` and then accept a pairing prompt on your TV.

If you have python 3.8+ installed on the system, it will use your system python, else it will download portable python from the official python.org site. It will also open the incoming 50000/TCP firewall rule for you while the script runs and will clean it up afterwards (that is why the bat script will ask you for admin access).


## usage (android)

install termux from f-droid and not from google play store, then

```bash
pkg install -y python git openssh   # openssh is needed only for flipperbro
git clone https://github.com/slatinsky/manifestbro.git
cd manifestbro
python3 manifestbro.py
```

then accept a pairing prompt on your TV.

## usage (linux, mac)

install python3 and git using your system package manager, then

```bash
git clone https://github.com/slatinsky/manifestbro.git
cd manifestbro
python3 manifestbro.py
```

then accept a pairing prompt on your TV. Don't forget to allow incoming 50000/TCP if you use firewall.

## logs

the script will put logs into `logs/` folder, useful for bug reports.


## how it works

the script automatically finds your TV on your local network via SSDP, connects to it via SSAP, elevates to root and installs homebrew channel.

if any autodetection fails, you can override it with cli params like in this example:
```bash
python3 manifestbro.py --local-ip 192.168.77.167 --local-port 50000 --tv-ip 192.168.77.113
```

## license

GNU AGPL v3.0 - see [LICENSE](LICENSE).

If you fork or redistribute this project, please give it a different name and branding so users don't confuse it with the original.
