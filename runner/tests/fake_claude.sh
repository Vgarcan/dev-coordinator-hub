#!/bin/sh
# Stands in for the official program. It reports what the jail lets it see.
if [ "$1" = --version ]; then echo '2.0.0 (Claude Code)'; exit 0; fi
if [ "$1" = auth ]; then
  if [ -e "$CLAUDE_CONFIG_DIR/session" ]; then echo '{"loggedIn": true}'; else echo '{"loggedIn": false}'; exit 1; fi
  exit 0
fi
if [ "$2" = /usage ]; then
  # The file "used" holds the two percentages. Without it the plan says nothing.
  if [ -n "$CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" ] || [ ! -e "$CLAUDE_CONFIG_DIR/used" ]; then limits=null; else
    read -r five week < "$CLAUDE_CONFIG_DIR/used"
    limits="{\"limits\":[{\"kind\":\"session\",\"percent\":$five,\"resets_at\":\"2099-01-01T03:00:00+00:00\"},{\"kind\":\"weekly_all\",\"percent\":$week,\"resets_at\":null},{\"kind\":\"weekly_scoped\",\"percent\":99}]}"
  fi
  echo "{\"type\":\"assistant\",\"message\":{\"content\":[]},\"usage_report\":{\"rate_limits\":$limits}}"
  echo '{"type":"result","subtype":"success","num_turns":0}'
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
for path in /home/*/.ssh /home/*/.config /var/run/docker.sock /run/docker.sock .env ignored.txt /pictures/*; do
  [ -e "$path" ] && seen="$seen $path"
done
touch escaped 2>/dev/null && seen="$seen writable"
[ -n "$LEAK" ] && seen="$seen environment"
case "$prompt" in *README.md*) listed=si;; *) listed=no;; esac
case "$prompt" in *"Notes from an earlier reading"*) listed="$listed notas";; esac
reply() { # tokens read, tokens written, structured output
  echo "{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"modelUsage\":{\"claude-main\":{\"inputTokens\":$1,\"outputTokens\":$2}},\"structured_output\":$3}"
  exit 0
}
blank='"question":"","options":[],"suggestion":""'
if grep -q '"department"' /tmp/schema.json; then
  # The project manager. It must have no tools and no copy of the project.
  case "$*" in *"--tools  --strict"*) ;; *) reply 1 1 "{\"action\":\"answer\",\"answer\":\"had tools\",\"department\":\"\",$blank}";; esac
  [ -e README.md ] && reply 1 1 "{\"action\":\"answer\",\"answer\":\"had files\",\"department\":\"\",$blank}"
  reply 200 20 "{\"action\":\"assign\",\"answer\":\"\",\"department\":\"Development\",$blank}"
fi
if grep -q '"hires"' /tmp/schema.json; then
  # The head of a department hires once and then answers, saying what reached it.
  case "$prompt" in *"NOTE ONE"*) ;; *) reply 500 50 "{\"action\":\"hire\",\"answer\":\"so far\",\"hires\":[{\"who\":\"Explorer\",\"task\":\"Look at README\"}],$blank,\"learned\":[]}";; esac
  case "$prompt" in *"README.md: says hello"*) known=yes;; *) known=no;; esac
  reply 600 60 "{\"action\":\"answer\",\"answer\":\"final known:$known\",\"hires\":[],$blank,\"learned\":[]}"
fi
if grep -q '"open"' /tmp/schema.json; then
  # A note for the next agent. It says whether it could read the earlier ones.
  case "$prompt" in *"NOTE ONE"*) had=yes;; *) had=no;; esac
  echo "{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"modelUsage\":{\"claude-main\":{\"inputTokens\":1000,\"outputTokens\":100}},\"structured_output\":{\"summary\":\"NOTE ONE earlier:$had\",\"files\":[\"README.md:1\",\"\"],\"open\":[],\"learned\":[{\"path\":\"/work/README.md:3\",\"about\":\"says hello\"},{\"path\":\"nope.py\",\"about\":\"x\"}]}}"
  exit 0
fi
if grep -q '"answer"' /tmp/schema.json && [ -e "$CLAUDE_CONFIG_DIR/answers" ]; then
  case "$prompt" in *"NOTE ONE"*) had=yes;; *) had=no;; esac
  case "$prompt" in *"goes on with a conversation"*"What is wrong here?"*) had="$had said:yes";; *"/pictures/"*) had="$had said:no";; esac
  [ -e /pictures/1.jpg ] && had="$had seen:$seen"
  echo "{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"modelUsage\":{\"claude-main\":{\"inputTokens\":500,\"outputTokens\":50}},\"structured_output\":{\"answer\":\"final earlier:$had\"}}"
  exit 0
fi
echo '{"type":"system","subtype":"init"}'
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"/work/README.md"}}]}}'
echo "{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false,\"modelUsage\":{\"claude-main\":{\"inputTokens\":100,\"cacheCreationInputTokens\":900,\"cacheReadInputTokens\":5000,\"outputTokens\":300},\"claude-helper\":{\"inputTokens\":10,\"outputTokens\":5}},\"structured_output\":{\"summary\":\"visible:$seen; lista:$listed; $(cat README.md)\",\"stack\":[\"sh\"],\"commands\":[{\"name\":\"probar\",\"command\":\"make test\",\"source\":\"README.md\"}],\"layout\":[],\"risks\":[],\"questions\":[],\"next_steps\":[\"Uno\"]}}"
