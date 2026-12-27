# Alles, was pipeline.py braucht. Der Projektordner selbst wird erst beim Start eingebunden (compose.yaml).
FROM python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates unzip build-essential \
 && rm -rf /var/lib/apt/lists/*

# tttool 1.11 (statisches Linux-Programm, nur x86_64)
RUN curl -fsSL -o /tmp/t.zip https://github.com/entropia/tip-toi-reveng/releases/download/1.11/tttool-1.11.zip \
 && unzip -p /tmp/t.zip tttool-1.11/linux/tttool > /usr/local/bin/tttool \
 && chmod 755 /usr/local/bin/tttool && rm /tmp/t.zip

# Claude Code für die Übersetzung, Anmeldung über CLAUDE_CODE_OAUTH_TOKEN in .env
RUN export HOME=/tmp/claude && mkdir -p "$HOME" \
 && curl -fsSL https://claude.ai/install.sh | bash \
 && cp -L "$HOME/.local/bin/claude" /usr/local/bin/claude && chmod 755 /usr/local/bin/claude \
 && rm -rf /tmp/claude

COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Beschreibbar für jeden Benutzer: der Container läuft mit der Nummer des Server-Benutzers
RUN mkdir -p /home/tiptoi/.cache && chmod -R 777 /home/tiptoi
ENV HOME=/home/tiptoi PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DISABLE_AUTOUPDATER=1

WORKDIR /app
ENTRYPOINT ["python", "pipeline.py"]
CMD ["--help"]
