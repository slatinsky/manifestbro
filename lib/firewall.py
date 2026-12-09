## Windows only: open ports in the Windows firewall while launcher.py runs
##
## changing the firewall needs admin, but we don't need to run the entire of launcher.py as admin,
## so we run this (firewall.py) file again as a hidden admin process (one UAC prompt), see the bottom of this file (the __name__ part runs as admin):
## it adds the firewall rules, waits until launcher.py exits (launcher_process) and removes them. Because it is a different process, it even handles hard kills of launcher.py in task manager. The only case it won't handle is hard restart of computer where launcher.py is running
## but even if it doesn't get cleanup properly, the `allow_from` makes sure only the TV can connect back an no one else, so it won't create a massive hole in the firewall
##
## using `sys.executable`` is a clever way to point to the current python3, so it even works with portable python from `launcher-windows.bat``
## note that we can't import other files from lib folder there, else it will break with portable python3! Keep it at standard library.
##
## usage: from lib import firewall -> firewall.open_ports(tcp_ports=[50000], udp_ports=[1900], allow_from=tv.ip)
## (another launcher passes its own rule_name, so the launchers never delete each other's rules when they run at the same time)

import ctypes, os, subprocess, sys

RULE_NAME = "ssaplauncher"  ## the default name of our firewall rules


## open the ports until this script exits
## allow_from = who may connect: an IP, or "localsubnet" for anyone on the local network
## rule_name = the name of the firewall rules, every launcher should use its own (the rules with that name are replaced, then removed at exit)
## asks for admin rights (UAC prompt), returns False if the user said no
def open_ports(tcp_ports=(), udp_ports=(), allow_from="localsubnet", rule_name=RULE_NAME):
    if os.name != "nt":
        return True  ## only windows needs this
    tcp, udp = ",".join(map(str, tcp_ports)), ",".join(map(str, udp_ports))
    opening = " and ".join(f"{protocol} {ports}" for protocol, ports in (("TCP", tcp), ("UDP", udp)) if ports)
    print(f"asking for admin rights to open {opening} for {allow_from} in the Windows firewall", flush=True)
    args = [os.path.abspath(__file__), str(os.getpid()), tcp, udp, allow_from, rule_name]
    ## "runas" = as admin, 0 = hidden window, more than 32 = it started
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, subprocess.list2cmdline(args), None, 0) > 32


def netsh(*args):
    subprocess.run(["netsh", "advfirewall", "firewall", *args])


## the hidden admin process started by open_ports
if __name__ == "__main__" and os.name == "nt":
    pid, tcp_ports, udp_ports, allow_from, rule_name = sys.argv[1:]
    launcher_process = ctypes.windll.kernel32.OpenProcess(0x00100000, False, int(pid))  ## 0x00100000 = SYNCHRONIZE, we only want to wait for it

    netsh("delete", "rule", f"name={rule_name}")  ## leftovers from last time (if the PC lost power while launcher.py was running)
    for protocol, ports in (("TCP", tcp_ports), ("UDP", udp_ports)):
        if ports:
            netsh("add", "rule", f"name={rule_name}", "dir=in", "action=allow", f"protocol={protocol}", f"localport={ports}", f"remoteip={allow_from}")

    ctypes.windll.kernel32.WaitForSingleObject(launcher_process, 0xFFFFFFFF)  ## 0xFFFFFFFF = INFINITE, until launcher.py exits
    netsh("delete", "rule", f"name={rule_name}")
