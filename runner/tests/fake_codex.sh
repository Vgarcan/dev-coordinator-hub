#!/bin/sh
# Stands in for the official Codex program, including its device sign-in.
case "$1 $2" in
  "--version ") echo 'codex-cli 9.9.9'; exit 0;;
  "debug models") echo '{"models":[{"slug":"gpt-test","visibility":"list"},{"slug":"oculto","visibility":"hide"}]}'; exit 0;;
  "login status") [ -e "$CODEX_HOME/auth.json" ]; exit $?;;
  "login --device-auth")
    printf '1. Open this link\n   \033[94mhttps://auth.openai.com/codex/device\033[0m\n'
    printf '2. Enter this one-time code\n   \033[94mABCD-12345\033[0m\n'
    sleep 1; echo '{}' > "$CODEX_HOME/auth.json"; exit 0;;
esac
prompt=$(cat)
if [ -e "$CODEX_HOME/caducada" ]; then echo 'Error: Not logged in. Run `codex login`' >&2; exit 1; fi
schema=no; [ -r /tmp/schema.json ] && schema=si
case "$prompt" in *"modelo malo"*) echo '{"type":"turn.failed","error":{"message":"The model does not exist"}}'; exit 1;; esac
case "$prompt" in *"Eres Ana"*) persona=si;; *) persona=no;; esac
echo '{"type":"thread.started","thread_id":"x"}'
echo '{"type":"item.started","item":{"id":"1","type":"command_execution","command":"cat README.md"}}'
echo '{"type":"item.completed","item":{"id":"0","type":"agent_message","text":"Voy a mirar"}}'
while [ $# -gt 0 ]; do
  case "$1" in --model|--effort) options="$options $1 $2"; shift;; esac
  shift
done
printf '{"type":"item.completed","item":{"id":"2","type":"agent_message","text":"{\\"answer\\":\\"esquema:%s persona:%s opciones:%s\\"}"}}\n' "$schema" "$persona" "$options"
echo '{"type":"turn.completed","usage":{"input_tokens":2000,"cached_input_tokens":1500,"output_tokens":120,"reasoning_output_tokens":20}}'
