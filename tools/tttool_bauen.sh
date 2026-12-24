#!/bin/bash
# Baut tttool aus dem Quellcode mit Spiel- und Programm-Unterstützung → ~/.local/bin/tttool-git
# Quelle: master (2026-07-20) + Branch "binaries", Konflikte gelöst in tttool_binaries.patch. Braucht Docker, ca. 25 min.
# Neueren Stand bauen: COMMIT anpassen; passt der Patch nicht mehr, Branch "binaries" neu mergen
# (oder prüfen, ob er inzwischen in master ist, dann ohne Patch bauen).
set -e -o pipefail
COMMIT="${COMMIT:-3044719c5e704380a0fbb2bf79ea1876b59cbceb}"
HIER="$(cd "$(dirname "$0")" && pwd)"
W="$(mktemp -d)"; mkdir "$W/out"
git clone -q https://github.com/entropia/tip-toi-reveng.git "$W/src"
git -C "$W/src" checkout -q "$COMMIT"
git -C "$W/src" apply "$HIER/tttool_binaries.patch"

# Das cabal im GHC-9.2.8-Image ist zu alt für Hackage, das neue braucht eine neuere glibc:
# cabal samt Bibliotheken aus dem aktuellen Image holen und auf diese Bibliotheken umbiegen.
docker run --rm -v "$W/out:/out" haskell:slim sh -c '
  cp "$(readlink -f "$(which cabal)")" /out/cabal; mkdir /out/nl; cd /lib/x86_64-linux-gnu
  cp -L libm.so.6 libz.so.1 libgmp.so.10 libc.so.6 libpthread.so.0 libdl.so.2 librt.so.1 libresolv.so.2 \
        libnss_dns.so.2 libnss_files.so.2 ld-linux-x86-64.so.2 /out/nl/; chmod -R a+rwX /out'
uvx patchelf --set-interpreter /out/nl/ld-linux-x86-64.so.2 --set-rpath /out/nl "$W/out/cabal"

docker run --rm --cpus 3 -v "$W/src:/src:ro" -v "$W/out:/out" haskell:9.2.8-slim bash -e -o pipefail -c '
  cp /out/cabal /usr/local/bin/cabal; export PATH=/usr/local/bin:$PATH
  git config --global --add safe.directory "*"; cp -r /src /w; cd /w
  cabal update; cabal build -j3 exe:tttool --ghc-options=-O1
  cp "$(cabal list-bin -v0 exe:tttool | tail -1)" /out/tttool'
install -m 755 "$W/out/tttool" ~/.local/bin/tttool-git
~/.local/bin/tttool-git --help | sed -n 4p
echo "Fertig: ~/.local/bin/tttool-git  (Arbeitsordner: $W)"
