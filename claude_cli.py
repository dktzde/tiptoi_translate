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


# Meldungen, bei denen Wiederholen nichts bringt
BLOCKED = ("login", "log in", "limit reached", "usage limit", "hit your", "unknown option", "unknown argument")


class ClaudeError(RuntimeError):
    """claude -p hat keine brauchbare Antwort geliefert."""


class ClaudeBlocked(ClaudeError):
    """Weitere Aufrufe sind zwecklos: claude fehlt, ist veraltet, nicht angemeldet oder das Kontingent ist leer."""


class ClaudeTruncated(ClaudeError):
    """Die Antwort war zu lang und wurde abgeschnitten."""


class ClaudeEmpty(ClaudeError):
    """Claude hat auch nach mehreren Versuchen eine leere Antwort geliefert."""


def _call(cmd: list[str], text: str) -> str:
    # Leerer Arbeitsordner, keine Werkzeuge, keine CLAUDE.md: reine Textantwort
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, input=text, capture_output=True, text=True, encoding="utf-8",
                           timeout=TIMEOUT, cwd=cwd)
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    answer = str(data.get("result") or "").strip()
    if data.get("stop_reason") == "max_tokens":
        raise ClaudeTruncated("Antwort abgeschnitten")
    if "result" in data and not (answer or p.returncode or data.get("is_error") or data.get("errors")):
        raise ClaudeEmpty("leere Antwort")
    if p.returncode != 0 or data.get("is_error") or not answer:
        errors = data.get("errors") or []
        errors = "; ".join(map(str, errors)) if isinstance(errors, list) else str(errors)
        raise ClaudeError(answer or errors or p.stderr.strip()[-300:] or f"keine Antwort (Exit-Code {p.returncode})")
    return answer


def modell() -> str:
    return os.getenv("TIPTOI_CLAUDE_MODEL") or "sonnet"


def ask_claude(system_prompt: str, text: str) -> str:
    """Schickt text an Claude und gibt die Antwort zurück. Wirft ClaudeError, wenn es endgültig nicht klappt,
    ClaudeBlocked, wenn auch alle weiteren Anfragen scheitern würden."""
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeBlocked("Befehl `claude` nicht gefunden – Claude Code installieren und einmal anmelden")
    cmd = [os.path.abspath(exe), "-p", "--model", modell(), "--tools", "", "--safe-mode",
           "--no-session-persistence", "--output-format", "json", "--system-prompt", system_prompt]
    for wait in (*WAITS, None):
        try:
            return _call(cmd, text)
        except ClaudeTruncated:
            raise
        except (ClaudeError, subprocess.TimeoutExpired) as e:
            if any(s in str(e).lower() for s in BLOCKED):
                hint = " – bitte `claude update` ausführen" if "unknown" in str(e).lower() else ""
                raise ClaudeBlocked(f"claude -p: {e}{hint}") from e
            if wait is None:
                art = ClaudeEmpty if isinstance(e, ClaudeEmpty) else ClaudeError
                raise art(f"claude -p: {e}") from e
            print(f"  ⚠ claude -p: {e} – neuer Versuch in {wait}s", flush=True)
            time.sleep(wait)
    raise AssertionError("unerreichbar")
