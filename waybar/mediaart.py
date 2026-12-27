#!/usr/bin/env python3
"""Capa em alta resolução para o "Tocando agora".

Navegadores (Chromium etc.) só expõem miniaturas minúsculas via MPRIS (ex.: 150x83).
Quando a capa original é pequena, busca a capa oficial na iTunes Search API
(até 1000x1000) e só aceita o resultado se título e artista baterem com a faixa.
Só o título/artista da faixa saem da máquina. Resultados (inclusive "não achei")
ficam em cache em disco e na memória.

Uso (CLI, p/ o hyprlock):  mediaart.py <título> <artista> [capa-original]
  -> imprime o melhor arquivo de capa (o original se nada melhor existir).
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse

CACHE = f"/run/user/{os.getuid()}/waybar-media"
MIN_SIDE = 400       # abaixo disso a capa original é considerada pequena
_MEM = {}
_LOCK = threading.Lock()
NONE_TTL = 1800      # "não achei" vale 30 min (pode ter sido falha de rede)


def _run(cmd, timeout=8):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).stdout
    except Exception:
        return b""


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[\(\[][^)\]]*[\)\]]", " ", s)               # (Official Video), [HD]...
    s = re.sub(r"\b(official|video|audio|lyrics?|hd|4k|remaster(ed)?|ao vivo|live)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def clean_artist(a):
    return re.sub(r"(vevo|\s*-\s*topic|official)$", "", a or "", flags=re.I).strip()


def side(path):
    """Menor lado da imagem (px) sem decodificá-la; 0 se ilegível."""
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        info = GdkPixbuf.Pixbuf.get_file_info(path)
        return min(info[1], info[2]) if info and info[0] else 0
    except Exception:
        return 0


def lookup(title, artist):
    """Caminho da capa em alta, ou None. Serializado: um único download por faixa."""
    with _LOCK:
        return _lookup(title, artist)


def _lookup(title, artist):
    key = (title, artist)
    if key in _MEM:
        return _MEM[key]
    os.makedirs(CACHE, exist_ok=True)
    stem = os.path.join(CACHE, "hi-" + hashlib.md5(f"{title}|{artist}".encode()).hexdigest())
    if os.path.exists(stem + ".none"):
        if time.time() - os.path.getmtime(stem + ".none") < NONE_TTL:
            _MEM[key] = None
            return None
        os.remove(stem + ".none")
    if os.path.exists(stem + ".img"):
        if side(stem + ".img") > 0:
            _MEM[key] = stem + ".img"
            return _MEM[key]
        os.remove(stem + ".img")  # arquivo corrompido

    a = clean_artist(artist)
    term = title if norm(a) in norm(title) else f"{title} {a}".strip()
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "song", "limit": 8})
    found = None
    try:
        data = json.loads(_run(["curl", "-sfL", "--max-time", "6", url]) or b"{}")
        nt, na, nboth = norm(title), norm(a), norm(f"{title} {a}")
        for r in data.get("results", []):
            rt, ra = norm(r.get("trackName", "")), norm(r.get("artistName", ""))
            if rt and rt in nt and ra and (ra in nboth or na in ra or ra in na):
                found = r.get("artworkUrl100", "").replace("100x100bb", "1000x1000bb")
                break
    except Exception:
        found = None
    if found:
        tmp = f"{stem}.{os.getpid()}.part"
        _run(["curl", "-sfL", "--max-time", "8", "-o", tmp, found], 10)
        if os.path.exists(tmp) and side(tmp) > 0:
            os.replace(tmp, stem + ".img")  # publicação atômica: ninguém lê arquivo pela metade
            _MEM[key] = stem + ".img"
            return _MEM[key]
        if os.path.exists(tmp):
            os.remove(tmp)
    open(stem + ".none", "w").close()
    _MEM[key] = None
    return None


def best(title, artist, current):
    """Devolve a melhor capa: a original se for boa; senão a da busca; senão a original."""
    if current and side(current) >= MIN_SIDE:
        return current
    return lookup(title, artist) or current


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        r = best(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
        if r:
            print(r)
