"""Runs inside the closed zone of a check, with the Python of the system and nothing else. It starts the command of the project.

There is no network there. What the command sends to the address in HTTPS_PROXY goes through one file to the gate of the
runner, outside, which decides. See gate.py.
"""
import os
import socket
import subprocess
import sys
import threading


def pour(source, target):
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            target.sendall(data)
    except OSError:
        pass
    try:
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def attend(door, gate):
    while True:
        inner = door.accept()[0]
        outer = socket.socket(socket.AF_UNIX)
        try:
            outer.connect(gate)
        except OSError:
            inner.close()
            continue
        for pair in ((inner, outer), (outer, inner)):
            threading.Thread(target=pour, args=pair, daemon=True).start()


def main(gate, words):
    door = socket.socket()
    door.bind(('127.0.0.1', 0))
    door.listen(50)
    threading.Thread(target=attend, args=(door, gate), daemon=True).start()
    address = 'http://127.0.0.1:%d' % door.getsockname()[1]
    extra = {'HTTPS_PROXY': address, 'https_proxy': address, 'NO_PROXY': 'localhost,127.0.0.1', 'no_proxy': 'localhost,127.0.0.1', 'NODE_USE_ENV_PROXY': '1'}
    return subprocess.call(words, env=dict(os.environ, **extra))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2:]) & 255)
