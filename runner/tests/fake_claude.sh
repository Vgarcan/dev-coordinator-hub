#!/bin/sh
# Stands in for the official program. It reports what the jail lets it see.
if [ "$1" = --version ]; then echo '2.0.0 (Claude Code)'; exit 0; fi
if [ "$1" = auth ]; then
  if [ -e "$CLAUDE_CONFIG_DIR/session" ]; then echo '{"loggedIn": true}'; else echo '{"loggedIn": false}'; exit 1; fi
  exit 0
fi
prompt=$(cat)
mode=$(cat "$CLAUDE_CONFIG_DIR/session")
case "$mode" in
  login) echo '{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login"}'; exit 1;;
  crash) echo 'boom' >&2; exit 3;;
  slow) sleep 60;;
  model) echo '{"type":"result","subtype":"success","is_error":true,"result":"There is an issue with the selected model (x)"}'; exit 1;;
  shapeless) echo '{"type":"result","subtype":"success","is_error":false,"result":"hola"}'; exit 0;;
esac
seen=
for path in /home/*/.ssh /home/*/.config /var/run/docker.sock /run/docker.sock .env ignored.txt; do
  [ -e "$path" ] && seen="$seen $path"
done
touch escaped 2>/dev/null && seen="$seen writable"
[ -n "$LEAK" ] && seen="$seen environment"
case "$prompt" in *README.md*) listed=si;; *) listed=no;; esac
echo '{"type":"system","subtype":"init"}'
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"/work/README.md"}}]}}'
echo "{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"structured_output\":{\"summary\":\"visible:$seen; lista:$listed; $(cat README.md)\",\"stack\":[\"sh\"],\"commands\":[{\"name\":\"probar\",\"command\":\"make test\",\"source\":\"README.md\"}],\"layout\":[],\"risks\":[],\"questions\":[],\"next_steps\":[\"Uno\"]}}"
