"""The only way out of a check that uses real keys: to the addresses that were closed together with them, and nowhere else.

It never sees what is said: the command of the project speaks with the other side through it, encrypted. What it knows is the
name that was asked for, and that is what it decides on. Names that lead to this computer or to the network around it are refused.
"""
import ipaddress
import re
import socket
import threading
import time

HEAD, WAIT, IDLE, AT_ONCE = 8192, 15, 120, 20
# Ways to write an address of the old kind inside one of the new kind, and the private ones of before.
INSIDE = [ipaddress.ip_network(net) for net in ('::/96', '::ffff:0:0:0/96', '64:ff9b::/96', '64:ff9b:1::/48', '2001::/32', '2002::/16', 'fec0::/10')]
ASKED = re.compile(rb'CONNECT ([A-Za-z0-9.-]{1,253}):([0-9]{1,5}) HTTP/1\.[01]')


def outside(host, port):
    """Where a name leads, when it is out there on the internet."""
    found = [row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    for address in found:
        about = ipaddress.ip_address(address.partition('%')[0])
        about = getattr(about, 'ipv4_mapped', None) or about
        if not about.is_global or about.is_multicast:
            raise OSError('It leads to this computer or to the network around it.')
        if about.version == 6 and any(about in net for net in INSIDE) or _own(about):
            raise OSError('It leads to this computer or to the network around it.')
    return found


def _own(about):
    """Whether it is an address of this computer, which only then can be taken."""
    with socket.socket(socket.AF_INET6 if about.version == 6 else socket.AF_INET, socket.SOCK_DGRAM) as trial:
        try:
            trial.bind((str(about), 0))
            return True
        except OSError:
            return False


class Gate:
    def __init__(self, path, hosts, find=outside):
        self.hosts = {item if ':' in item else f'{item}:443' for item in hosts}
        self.find, self.refused, self.open, self.turns = find, [], set(), threading.Semaphore(AT_ONCE)
        self.door = socket.socket(socket.AF_UNIX)
        self.door.bind(str(path))
        self.door.listen(50)
        threading.Thread(target=self._wait, daemon=True).start()

    def close(self):
        """Cut everything at once: when the command ends, so does what it started."""
        for item in (self.door, *list(self.open)):
            try:
                item.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            item.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _wait(self):
        while True:
            self.turns.acquire()  # The rest wait outside, where they take nothing from the runner.
            try:
                inner = self.door.accept()[0]
            except OSError:
                return
            threading.Thread(target=self._attend, args=(inner,), daemon=True).start()

    def _attend(self, inner):
        outer = None
        self.open.add(inner)
        try:
            outer, rest = self._ask(inner)
            if outer:
                self.open.add(outer)
                self._carry(inner, outer, rest)
        except OSError:
            pass
        finally:
            for item in (inner, outer):
                if item:
                    self.open.discard(item)
                    item.close()
            self.turns.release()

    def _ask(self, inner):
        """Read what it wants and open it, or say no."""
        data, end = b'', time.monotonic() + WAIT
        while b'\r\n\r\n' not in data:
            inner.settimeout(max(.01, end - time.monotonic()))  # All of it in that time, and not each letter.
            piece = inner.recv(4096)
            data += piece
            if not piece or len(data) > HEAD:
                return None, b''
        head, _, rest = data.partition(b'\r\n\r\n')
        asked = ASKED.fullmatch(head.split(b'\r\n')[0])
        name = f'{asked[1].decode().lower()}:{int(asked[2])}' if asked else ''
        if name not in self.hosts:
            if name and name not in self.refused and len(self.refused) < 5:
                self.refused.append(name)
            inner.sendall(b'HTTP/1.1 403 Not an address of these keys\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            return None, b''
        inner.settimeout(WAIT)
        host, port = name.rsplit(':', 1)
        for address in self._places(host, int(port)):
            try:
                outer = socket.create_connection((address, int(port)), timeout=WAIT)
                break
            except OSError:
                continue
        else:
            inner.sendall(b'HTTP/1.1 502 It does not answer\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            return None, b''
        inner.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
        return outer, rest

    def _places(self, host, port):
        try:
            return self.find(host, port)
        except (OSError, ValueError, UnicodeError):
            return []

    def _carry(self, inner, outer, rest):
        if rest:
            outer.sendall(rest)

        def pour(source, target):
            try:
                while data := source.recv(65536):
                    target.sendall(data)
                target.shutdown(socket.SHUT_WR)
            except OSError:
                for item in (source, target):
                    try:
                        item.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
        for item in (inner, outer):
            item.settimeout(IDLE)
        back = threading.Thread(target=pour, args=(outer, inner), daemon=True)
        back.start()
        pour(inner, outer)
        back.join()
