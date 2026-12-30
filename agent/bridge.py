"""Runs one request with the Python of Hermes Agent, for nex-agent.

Hermes' command line prints an answer only when it is complete, says nothing about
the reason of a failure, and waits two minutes when the model asks a question that
nobody can see. This file starts the same command line, but

* passes every piece of the answer on as soon as it comes,
* reports why a request failed,
* gives the model no tools at all, and the instructions of NEX OS.

The request is JSON on standard input, so that other users of the computer cannot
read the question in the list of processes. Every reply is one line that starts
with MARK, followed by JSON.
"""
import json
import os
import re
import sys

MARK = "\x1enex:"
SOURCE = "nex"


def say(**data):
    sys.__stdout__.write(MARK + json.dumps(data) + "\n")
    sys.__stdout__.flush()


def ask(request):
    from run_agent import AIAgent

    system = request["system"]
    original = AIAgent.run_conversation

    def run_conversation(self, user_message, system_message=None, *args, **kwargs):
        # No tools: nothing can run, and models without tool support work too.
        self.tools, self.valid_tool_names = [], set()
        self._cached_system_prompt = system
        self._build_system_prompt = lambda *_a, **_k: system
        self.ephemeral_system_prompt = None
        kwargs["stream_callback"] = lambda text: say(delta=text) if text else None
        say(model=str(getattr(self, "model", "")))
        result = original(self, user_message, None, *args, **kwargs)
        if isinstance(result, dict):
            answer = result.get("final_response") or ""
            if result.get("failed") or not answer:
                say(error=str(result.get("error") or answer)[:2000], reason=str(result.get("failure_reason") or ""))
            else:
                say(answer=answer, session=str(getattr(self, "session_id", "") or ""))
        return result

    AIAgent.run_conversation = run_conversation
    from hermes_cli.main import main

    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # Hermes prints the answer once more at the end

    # The toolset must never be empty: in Hermes 0.19 that would enable every tool.
    sys.argv = ["hermes", "chat", "--quiet", "--cli", "--ignore-rules", "--source", SOURCE, "--toolsets", "clarify", "--max-turns", "2"]
    if request.get("session"):
        sys.argv += ["--resume", request["session"]]
    sys.argv.append("--query=" + request["prompt"])
    return main()


def plain(text):
    """The words of the user, without attached files and the instructions of older versions."""
    if isinstance(text, list):
        text = "\n".join(p.get("text", "") for p in text if isinstance(p, dict))
    text = str(text or "")
    if text.startswith("You are NEX Assistant"):
        text = text.partition("\n\n")[2]
    text = re.sub(r"\n*<input>\n.*?\n</input>", "", text, flags=re.S)
    return re.sub(r'\n*<file name="([^"\n]*)">\n.*?\n</file>', r"\n📎 \1", text, flags=re.S).strip()


def store(read_only=True):
    from hermes_constants import get_hermes_home
    from hermes_state import SessionDB

    path = get_hermes_home() / "state.db"
    return SessionDB(path, read_only=read_only) if path.is_file() else None


def history(_request):
    db, rows = store(), []
    for s in db.list_sessions_rich(source=SOURCE, limit=100, order_by_last_active=True) if db else []:
        messages = db.get_messages_as_conversation(s["id"])
        first = next((plain(m.get("content")) for m in messages if m.get("role") == "user"), "")
        if first and any(m.get("role") == "assistant" and m.get("content") for m in messages):  # failed questions have no answer
            rows.append({"id": s["id"], "title": " ".join(first.split())[:80], "time": s.get("last_active") or s.get("started_at")})
    say(history=rows)


def show(request):
    db = store()
    messages = db.get_messages_as_conversation(request["session"]) if db else []
    say(messages=[{"role": m["role"], "text": plain(m["content"]) if m["role"] == "user" else str(m["content"])}
                  for m in messages if m.get("role") in ("user", "assistant") and m.get("content")])


def delete(request):
    db = store(read_only=False)
    say(deleted=bool(db and (db.get_session(request["session"]) or {}).get("source") == SOURCE and db.delete_session(request["session"])))


if __name__ == "__main__":
    os.environ.setdefault("TIRITH_ENABLED", "false")
    data = json.load(sys.stdin)
    sys.stdin = open(os.devnull, encoding="utf-8")
    sys.exit({"ask": ask, "history": history, "show": show, "delete": delete}[data["do"]](data))
