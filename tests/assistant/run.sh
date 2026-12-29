#!/usr/bin/env bash
# End-to-end test of NEX Assistant: real Hermes Agent, fake local model.
# Usage: run.sh NEX_AGENT_BINARY   (as a normal user with Hermes installed)
set -uo pipefail
agent=$(readlink -f "$1"); here=$(cd "$(dirname "$0")" && pwd)
[[ $EUID -ne 0 ]] || { echo "run as a normal user" >&2; exit 2; }
work=$(mktemp -d); port=$((20000 + RANDOM % 20000)); fails=0
export HERMES_HOME=$work/hermes XDG_STATE_HOME=$work/state XDG_CONFIG_HOME=$work/config
mkdir -p "$HERMES_HOME"
python3 "$here/fake_llm.py" "$port" "$work/requests" & server=$!
trap 'kill $server 2>/dev/null; rm -rf "$work"' EXIT
ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fails=$((fails + 1)); }
expect() { local n=$1; shift; if "$@"; then ok "$n"; else bad "$n"; fi; }
tty_run() { # answer command... : run with a pseudo terminal and type an answer
  local answer=$1; shift
  ANSWER=$answer python3 -c '
import os, pty, sys, time
sent = False
def master(fd):
    global sent
    d = os.read(fd, 4096)
    if b"[y/N]" in d and not sent:
        sent = True; os.write(fd, os.environ["ANSWER"].encode() + b"\n")
    return d
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:], master, lambda fd: b"")))' "$@"; }
sleep 1

"$agent" setup --local "http://127.0.0.1:$port/v1" --model fake > "$work/setup" 2>&1 ||
  { cat "$work/setup"; echo "assistant: setup failed, tests cannot continue" >&2; exit 1; }
expect "setup writes the local provider" grep -q "127.0.0.1:$port" "$HERMES_HOME/config.yaml"
expect "setup requires human approval in Hermes" grep -Eq "mode: *['\"]?manual" "$HERMES_HOME/config.yaml"

echo "SELECTED-CONTENT" > "$work/note.txt"
"$agent" ask --json "apa kabar" --file "$work/note.txt" < /dev/null > "$work/answer" 2> "$work/err" || cat "$work/err"
expect "ask returns answer, command and session" python3 -c '
import json, sys; d = json.load(open(sys.argv[1]))
assert "model palsu" in d["answer"] and d["commands"] == ["echo nex-ok"] and d["session"], d' "$work/answer"
expect "the selected file was sent" grep -q SELECTED-CONTENT "$work/requests"
expect "the model never receives a tool that can act" python3 -c '
import json, sys
used = {t for l in open(sys.argv[1]) for t in json.loads(l)["tools"]}
assert used <= {"clarify"}, used' "$work/requests"

n=$(wc -l < "$work/requests"); mkdir -p "$work/.ssh"; echo x > "$work/.ssh/id_test"; ln -s "$work/.ssh/id_test" "$work/innocent.txt"
"$agent" ask q --file "$work/innocent.txt" < /dev/null > /dev/null 2>&1
expect "a link to an SSH key is refused before sending" test "$n" = "$(wc -l < "$work/requests")"

"$agent" execute "touch $work/ran" < /dev/null > /dev/null 2>&1
expect "no terminal means no execution" test ! -e "$work/ran"
tty_run n "$agent" execute "touch $work/ran" > "$work/pty"
expect "declining does not run the command" test ! -e "$work/ran"
expect "the command is shown before approval" grep -q "touch $work/ran" "$work/pty"
tty_run y "$agent" execute "touch $work/ran" > /dev/null
expect "approving runs the command" test -e "$work/ran"

# An own provider: base URL and API key
key_seen() { "$agent" ask halo < /dev/null > /dev/null 2>&1; tail -1 "$work/requests" | grep -qF "\"key\": \"Bearer $1\""; }
own() { "$agent" setup --url "$1" --model fake --key-stdin > "$work/setup" 2>&1; }
echo "OTHER=1" > "$HERMES_HOME/.env"
expect "own base URL and key are saved" own "http://127.0.0.1:$port/v1" <<< "sk-first-key-123456"
expect "the provider gets the key" key_seen sk-first-key-123456
expect "the key is only in the private file" bash -c "test \$(stat -c %a '$HERMES_HOME/.env') = 600 && ! grep -rlF sk-first '$HERMES_HOME' '$XDG_STATE_HOME' | grep -v '/.env$'"
expect "other lines of that file stay" grep -qx "OTHER=1" "$HERMES_HOME/.env"
own "http://127.0.0.1:$port/v1" <<< "sk-second-key-123456"
expect "a new key replaces the old one" key_seen sk-second-key-123456
own "http://api.example.com/v1" <<< "sk-third-key-123456"
expect "http on the internet is refused and changes nothing" key_seen sk-second-key-123456
own "http://127.0.0.1:$port/other/v1" <<< ""
expect "another address never gets the old key" bash -c "! grep -qF sk-second '$HERMES_HOME/.env'"
expect "and it answers without a key" bash -c "'$agent' ask halo < /dev/null 2> /dev/null | grep -q 'model palsu'"
expect "at the new address" bash -c "tail -1 '$work/requests' | grep -q '\"path\": \"/other/v1/' && ! tail -1 '$work/requests' | grep -qF sk-second"
log=$XDG_STATE_HOME/nex/assistant-audit.jsonl
expect "declined and approved are both audited" bash -c "grep -q declined '$log' && grep -q approved '$log' && grep -q finished '$log'"
expect "the audit log is private" test "$(stat -c %a "$log")" = 600

mkdir -p "$XDG_CONFIG_HOME/nex"; printf '[assistant]\noffline_only = true\n' > "$XDG_CONFIG_HOME/nex/settings.toml"
"$agent" ask halo < /dev/null > "$work/off" 2>&1; expect "offline mode works with a local model" grep -q "model palsu" "$work/off"
sed -i "s#http://127.0.0.1:$port#https://example.com#" "$HERMES_HOME/config.yaml"
"$agent" ask halo < /dev/null > "$work/off" 2>&1; expect "offline mode blocks a remote model" grep -q "offline-only" "$work/off"
echo; ((fails == 0)) && echo "assistant: all tests passed" || { echo "assistant: $fails failed"; exit 1; }
