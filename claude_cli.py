"""Übersetzen mit Claude Code: ruft `claude -p` auf (Anmeldung wie in Claude Code, kein API-Schlüssel nötig).

Modell ändern: Umgebungsvariable TIPTOI_CLAUDE_MODEL (Standard: sonnet), auch über .env.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

WAITS   = (10, 30, 60)   # Sekunden Pause vor den Wiederholungen
TIMEOUT = 600            # Sekunden pro Anfrage


class ClaudeError(RuntimeError):
    """claude -p fehlt, ist nicht angemeldet oder hat keine Antwort geliefert."""


def _call(cmd: list[str], text: str) -> str:
    # Leerer Arbeitsordner, keine Werkzeuge, keine CLAUDE.md: reine Textantwort
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, input=text, capture_output=True, text=True, encoding="utf-8",
                           timeout=TIMEOUT, cwd=cwd)
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        data = {}
    answer = (data.get("result") or "").strip()
    if p.returncode != 0 or data.get("is_error") or not answer:
        raise ClaudeError(answer or p.stderr.strip()[-300:] or f"keine Antwort (Exit-Code {p.returncode})")
    if data.get("stop_reason") == "max_tokens":
        raise ClaudeError("Antwort abgeschnitten")
    return answer


def ask_claude(system_prompt: str, text: str) -> str:
    """Schickt text an Claude und gibt die Antwort zurück. Wirft ClaudeError, wenn es endgültig nicht klappt."""
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeError("Befehl `claude` nicht gefunden – Claude Code installieren und einmal anmelden")
    cmd = [exe, "-p", "--model", os.getenv("TIPTOI_CLAUDE_MODEL") or "sonnet", "--tools", "", "--safe-mode",
           "--no-session-persistence", "--output-format", "json", "--system-prompt", system_prompt]
    for wait in (*WAITS, None):
        try:
            return _call(cmd, text)
        except (ClaudeError, subprocess.TimeoutExpired) as e:
            msg = str(e).lower()
            if wait is None or any(s in msg for s in ("login", "log in", "limit reached", "usage limit", "hit your")):
                raise ClaudeError(f"claude -p: {e}") from e
            print(f"  ⚠ claude -p: {e} – neuer Versuch in {wait}s", flush=True)
            time.sleep(wait)
    raise AssertionError("unerreichbar")
