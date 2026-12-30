#!/bin/sh
# Install or update the runner for the current user. Run it from a copy of this repository:
#   runner/install.sh --office https://office.example.com
set -eu
fail() { echo "Error: $1" >&2; exit 1; }
[ "$(id -u)" != 0 ] || fail 'ejecútalo con el usuario dueño de los proyectos, no con root.'
here=$(cd "$(dirname "$0")" && pwd)
for tool in git bwrap; do
  command -v "$tool" >/dev/null || fail "falta $tool. Pide al administrador que lo instale (bwrap está en el paquete bubblewrap)."
done
python=
# The active environment may belong to another project, so prefer the system's interpreters.
for name in /usr/local/bin/python3.14 /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/bin/python3.14 \
            /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11 /usr/local/bin/python3 /usr/bin/python3 python3; do
  if "$name" -c 'import sys, venv; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then python=$name; break; fi
done
[ -n "$python" ] || fail 'hace falta Python 3.11 o posterior.'
home=${XDG_DATA_HOME:-$HOME/.local/share}/dch-runner
[ -x "$home/bin/python" ] || "$python" -m venv "$home"
echo 'Instalando el runner…'
"$home/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade --force-reinstall "$here"
mkdir -p "$HOME/.local/bin"
ln -sfn "$home/bin/dch-runner" "$HOME/.local/bin/dch-runner"
exec "$home/bin/dch-runner" setup "$@"
