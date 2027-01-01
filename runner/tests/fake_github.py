"""A stand-in for GitHub: its list of repositories and real Git over HTTP, with a key. It would let anybody overwrite or delete."""
from base64 import b64decode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import threading

KEY = 'github_pat_' + 'K' * 40


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body=b'', **headers):
        self.send_response(code)
        for name, value in headers.items():
            self.send_header(name.replace('_', '-'), value)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        if self.headers.get('Transfer-Encoding') != 'chunked':
            return self.rfile.read(int(self.headers.get('Content-Length') or 0))
        found = b''
        while size := int(self.rfile.readline().strip(), 16):
            found += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        return found

    def do_GET(self):
        path, _, query = self.path.partition('?')
        self.server.seen.append((self.command, self.path, dict(self.headers)))
        said = self.headers.get('Authorization', '')
        if path == '/api/user/repos':
            if said != f'Bearer {self.server.key}':
                return self.reply(401, b'{"message": "Bad credentials"}')
            rows = [{'full_name': name, 'private': row['private'], 'size': row['size'], 'archived': row['archived']} for name, row in self.server.repos.items()]
            page = int(query.rpartition('page=')[2] or 1)
            more = {'GitHub_Authentication_Token_Expiration': self.server.ends} if self.server.ends else {}
            return self.reply(200, json.dumps(rows[(page - 1) * 100:page * 100]).encode(), **more)
        if path.startswith('/api/repos/'):
            row = self.server.repos.get(path.removeprefix('/api/repos/')) if said == f'Bearer {self.server.key}' else None
            return self.reply(200, json.dumps({'private': row['private']}).encode()) if row else self.reply(404, b'{}')
        name, _, rest = path.strip('/').partition('.git/')
        body = self.body()
        key = b64decode(said.removeprefix('Basic ')).decode().partition(':')[2] if said.startswith('Basic ') else ''
        if key != self.server.key:
            return self.reply(401, b'', WWW_Authenticate='Basic realm="GitHub"')
        if name not in self.server.repos:
            return self.reply(404, b'Repository not found.')
        if 'git-receive-pack' in self.path and not self.server.repos[name]['write']:
            return self.reply(403, b'Write access to repository not granted.')
        env = {'PATH': os.environ['PATH'], 'GIT_PROJECT_ROOT': str(self.server.root), 'GIT_HTTP_EXPORT_ALL': '1', 'REMOTE_USER': 'somebody', 'REQUEST_METHOD': self.command,
               'PATH_INFO': path, 'QUERY_STRING': query, 'CONTENT_TYPE': self.headers.get('Content-Type', ''), 'CONTENT_LENGTH': str(len(body)),
               'HTTP_CONTENT_ENCODING': self.headers.get('Content-Encoding', ''), 'GIT_PROTOCOL': self.headers.get('Git-Protocol', '')}
        out = subprocess.run(['git', 'http-backend'], input=body, env=env, capture_output=True).stdout
        head, _, data = out.partition(b'\r\n\r\n')
        rows = dict(row.split(': ', 1) for row in head.decode().split('\r\n') if ': ' in row)
        self.send_response(int(rows.pop('Status', '200').split(' ')[0]))
        for item in rows.items():
            self.send_header(*item)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET


class GitHub(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root):
        super().__init__(('127.0.0.1', 0), Handler)
        self.root, self.key, self.ends, self.repos, self.seen = root, KEY, '2099-01-31 10:00:00 UTC', {}, []
        self.url = f'http://127.0.0.1:{self.server_port}'
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def add(self, name, source=None, private=True, write=True, size=10, archived=False):
        """A repository there, empty or as a copy of a folder."""
        place = self.root / f'{name}.git'
        place.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', *(['clone', '-q', '--bare', str(source)] if source else ['init', '-q', '--bare', '-b', 'main']), str(place)], check=True, capture_output=True)
        for option in ('receive.denyNonFastForwards', 'receive.denyDeletes'):
            subprocess.run(['git', '-C', str(place), 'config', option, 'false'], check=True)
        self.repos[name] = {'private': private, 'write': write, 'size': size, 'archived': archived}
        return place

    def close(self):
        self.shutdown()
        self.server_close()
