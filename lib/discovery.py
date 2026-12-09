## find the TVs in the local network (SSDP), and our own IP which the TV can connect back to
## usage: from lib import discovery -> discovery.find_tvs(), discovery.local_ip_for(tv.ip)
##
## this file is very magical, handle with care
## it has to works on windows 10+, mac, linux and android (termux from f-droid), so the logic is very messy and I don't like it
##
## also the same_network() check is just a guess, where we assume that home network has subnet /24, maybe that could get improved on some platforms? (TODO)

import array, re, socket, struct, sys

from .console import gray

IFF_UP, IFF_LOOPBACK, IFF_POINTOPOINT, IFF_RUNNING, IFF_MULTICAST = 0x1, 0x8, 0x10, 0x40, 0x1000
MOBILE_DATA_NAMES = ("rmnet", "ccmni")  ## android mobile data (qualcomm, mediatek), in case a phone doesn't mark it as point-to-point


## linux and android: the network adapters with an IPv4 address, like ifconfig shows them: [(name, ip, flags)]
## asks the kernel with the SIOCGIFCONF ioctl, like ifconfig does - it works on android 11+ too,
## where socket.if_nameindex() and /proc/net/dev are blocked for apps (termux)
def ipv4_adapters():
    import fcntl  ## not on windows
    SIOCGIFCONF, SIOCGIFFLAGS = 0x8912, 0x8913
    ifreq_size = 40 if struct.calcsize("P") == 8 else 32  ## struct ifreq: 16 bytes of name + 24 bytes on 64-bit (16 on 32-bit)
    buffer = array.array("B", bytes(ifreq_size * 64))  ## room for 64 adapters, the kernel fills it in
    address, length = buffer.buffer_info()
    adapters = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        used = struct.unpack("iP", fcntl.ioctl(s.fileno(), SIOCGIFCONF, struct.pack("iP", length, address)))[0]
        data = buffer.tobytes()[:used]
        for i in range(0, used, ifreq_size):
            name = data[i:i + 16].split(b"\0", 1)[0]
            ip = socket.inet_ntoa(data[i + 20:i + 24])  ## after the name: address family (2 bytes), port (2), IPv4 address (4)
            request = struct.pack("16sH", name, 0) + bytes(ifreq_size - 18)
            flags = struct.unpack("16sH", fcntl.ioctl(s.fileno(), SIOCGIFFLAGS, request)[:18])[1]
            adapters.append((name.decode(), ip, flags))
    return adapters


## why we don't send SSDP via this adapter (None = we do)
## wifi, ethernet and wifi direct (p2p-wlan0-*) are fine, mobile data (rmnet*) and VPNs (tun*) are point-to-point
def skip_reason(name, flags):
    if flags & IFF_LOOPBACK:
        return "loopback"
    if flags & IFF_POINTOPOINT or name.startswith(MOBILE_DATA_NAMES):
        return "mobile data or VPN"
    if not (flags & IFF_UP and flags & IFF_RUNNING and flags & IFF_MULTICAST):
        return "down, or can't multicast"
    return None


## send the SSDP discovery message via all the network adapters and collect the answers for a second
## returns {TV IP: URL of its UPnP description (from "Location:" line of the answer)}
def find_tvs():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as finder:
        finder.settimeout(1)  ## one second for the replies shall be enough for MX: 1

        ## broadcast to all the adapters, not only to the default one
        ## this it a messy logic, because we want to support all the platforms
        ## 0.0.0.0 = the default adapter, works everywhere. Finding the others differs from platform to platform
        default = ("default", socket.inet_aton("0.0.0.0"))
        adapters = []  ## (name for the messages, value for IP_MULTICAST_IF)
        if sys.platform in ("linux", "android"):
            ## linux+android - every adapter with an IPv4 address, picked by its IP (works without root)
            ## not the default adapter: on a phone that can be the mobile data
            try:
                for name, ip, flags in ipv4_adapters():
                    reason = skip_reason(name, flags)
                    if reason:
                        print(gray(f"skipping adapter {name} ({ip}): {reason}"))
                    else:
                        adapters.append((f"{name} ({ip})", socket.inet_aton(ip)))
            except OSError as error:
                print(gray(f"can't list the adapters ({error})"))
        elif sys.platform == "darwin":
            ## mac - pick the adapters by index (struct ip_mreqn)
            adapters.append(default)
            try:
                adapters += [(name, struct.pack("=8xi", index)) for index, name in socket.if_nameindex()]
            except OSError as error:
                print(gray(f"can't list the adapters ({error}), sending SSDP discovery message only via the default adapter"))
        else:
            adapters.append(default)
            ## for windows (and only windows) the hostname resolves to the IPs of all the adapters
            ## (it could work on non-debian linux distros too, but the method above is more reliable on them)
            ## (for linux the hostname often resolves only to loopback (127.0.1.1 on debian/ubuntu))
            ## (on mac it may not resolve at all)
            try:
                adapters += [(ip, socket.inet_aton(ip)) for ip in socket.gethostbyname_ex(socket.gethostname())[2]]
            except OSError:
                pass  ## the hostname doesn't resolve, 0.0.0.0 fallback should "save" us
        if not adapters:  ## no usable adapter found, so let the OS pick one
            print(gray("no usable adapter found, sending SSDP discovery message only via the default adapter"))
            adapters.append(default)
        for name, adapter in adapters:
            try:
                print(gray(f"sending SSDP discovery message via adapter {name}"))
                finder.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, adapter)
                finder.sendto(b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\n'
                              b'ST: urn:lge-com:service:webos-second-screen:1\r\n\r\n', ("239.255.255.250", 1900))
            except OSError as error:  ## this adapter can't send multicast
                print(gray(f"skipping SSDP discovery via adapter {name} because of error {error}"))

        found_tvs = {}
        while True:
            try:
                answer, (ip, port) = finder.recvfrom(1024)
            except socket.timeout:
                break  ## no more answers
            location = re.search(rb"(?im)^location:\s*(\S+)", answer)
            found_tvs.setdefault(ip, location.group(1).decode() if location else None)
    return found_tvs


## are these two IPs in the same network? it's a guess: home networks are almost always /24 (like 192.168.1.x)
## (the real netmask needs different code on every OS, and a wrong guess only prints a warning)
def same_network(ip1, ip2):
    return ip1.split(".")[:3] == ip2.split(".")[:3]


## our IP which the TV can reach
## let's be lazy and fake that we are about to send UDP to the TV (we won't actually send it), the OS will tell us the correct IP we would send it from
def local_ip_for(tv_ip):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_faker:
        udp_faker.connect((tv_ip, 80))
        return udp_faker.getsockname()[0]
