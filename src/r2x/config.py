"""The command line's settings: which Response-2000 program folder r2x is linked to, and by
which route it runs Response.

`r2x setup --response FOLDER` writes the settings file once. It lives in
%APPDATA%\\r2x\\config.json on Windows and ~/.config/r2x/config.json elsewhere ($R2X_CONFIG names
another file). $R2X_RESPONSE, if set, names the folder instead, and $R2X_ALLOW_UNVERIFIED=1
allows another build of r2k.exe, as --allow-unverified does.

The route is how the worker is run (docs/internals.md, The two routes):

- "wine": on this machine, under Wine directly. Taken where $R2X_RESPONSE_DIR names the
  folder, as the worker itself reads it, or where the settings file says so
  (`r2x setup --route wine`).
- "docker": in r2x's image. Otherwise.

Standard library only.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from r2x.response import ALLOW_ENV


def config_path() -> Path:
    if os.environ.get("R2X_CONFIG"):
        return Path(os.environ["R2X_CONFIG"])
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "r2x" / "config.json"
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "r2x" / "config.json"


def load() -> dict:
    path = config_path()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot read {path}: {e}")


def save(settings: dict) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


WINE, DOCKER = "wine", "docker"
ROUTES = (WINE, DOCKER)
WORKER_ENV = "R2X_RESPONSE_DIR"     # the worker's own name for Response's folder


@dataclass
class Link:
    folder: Path | None         # None: not linked
    allow_unverified: bool
    source: str                 # where the folder came from, for messages
    route: str = DOCKER         # WINE or DOCKER


def link() -> Link:
    """The linked Response folder and the route: $R2X_RESPONSE_DIR (Wine directly), else
    $R2X_RESPONSE, else the settings file, by the settings file's route (Docker if it names
    none)."""
    settings = load()
    allow = os.environ.get(ALLOW_ENV) == "1" or bool(settings.get("allow_unverified"))
    if os.environ.get(WORKER_ENV):
        return Link(Path(os.environ[WORKER_ENV]), allow, f"${WORKER_ENV}", WINE)
    route = settings.get("route") if settings.get("route") in ROUTES else DOCKER
    if os.environ.get("R2X_RESPONSE"):
        return Link(Path(os.environ["R2X_RESPONSE"]), allow, "$R2X_RESPONSE", route)
    if settings.get("response"):
        return Link(Path(settings["response"]), allow, str(config_path()), route)
    return Link(None, allow, "", route)
