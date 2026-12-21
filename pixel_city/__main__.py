"""python -m pixel_city [--new] [--world NAME] [--size small|medium|large] [--seed N] [--speed X]"""
import argparse
import ctypes
import logging
import subprocess
import sys
import time
from pathlib import Path

from .config import LOGS, ROOT, SAVES, SETTINGS_FILE, WORLD_SIZES, Settings


def main() -> int:
    p = argparse.ArgumentParser(prog="pixel_city", description="A civilization that builds itself.")
    p.add_argument("--new", action="store_true", help="create a new world (existing worlds are kept)")
    p.add_argument("--world", help="open a saved world by folder name")
    p.add_argument("--list", action="store_true", help="list saved worlds")
    p.add_argument("--size", choices=WORLD_SIZES, help="size of a new world")
    p.add_argument("--seed", type=int, help="seed for a new world")
    p.add_argument("--speed", type=float, help="simulated seconds per real second (1 = real time)")
    p.add_argument("--models", action="store_true", help="list the Ollama models you can use")
    p.add_argument("--model", help="Ollama model for this run")
    p.add_argument("--no-ai", action="store_true", help="run without a language model")
    p.add_argument("--wallpaper", action="store_true", help="live behind the desktop icons, with a tray icon")
    p.add_argument("--autostart", choices=("on", "off"), help="start the wallpaper together with Windows")
    p.add_argument("--install", action="store_true", help="add PIXEL CITY to the Start menu")
    p.add_argument("--uninstall", action="store_true", help="remove it from the Start menu and Windows startup")
    p.add_argument("--host", action="store_true", help=argparse.SUPPRESS)                  # started by the keeper
    p.add_argument("--view", choices=("window", "wallpaper", "hand"), help=argparse.SUPPRESS)      # drawing processes
    p.add_argument("--area", help=argparse.SUPPRESS)
    p.add_argument("--look", default="24,3,2048,1", help=argparse.SUPPRESS)
    p.add_argument("--turn", type=float, default=0.0, help=argparse.SUPPRESS)
    p.add_argument("--hand", default="", help=argparse.SUPPRESS)                           # shared memory of the mouse
    p.add_argument("--owner", type=int, default=0, help=argparse.SUPPRESS)
    p.add_argument("--always", action="store_true", help=argparse.SUPPRESS)                # draw even when covered
    p.add_argument("--saves", type=Path, default=SAVES, help=argparse.SUPPRESS)
    p.add_argument("--seconds", type=float, help=argparse.SUPPRESS)      # automated tests
    p.add_argument("--hidden", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()

    from .persistence.store import WorldInUse, list_worlds
    if a.list:
        print("\n".join(w.name for w in list_worlds(a.saves)) or "no worlds yet")
        return 0

    if a.models:
        from .ai.ollama import Ollama, OllamaError
        try:
            best = Ollama().ready_model()
            print("\n".join(m + ("   (default)" if m == best else "") for m in Ollama().models()))
            return 0
        except OllamaError as exc:
            print(exc, file=sys.stderr)
            return 1

    if a.autostart:
        from .desktop import autostart
        autostart.switch(a.autostart == "on")
        print(f"start with Windows: {a.autostart}")
        return 0

    if a.install or a.uninstall:
        from .desktop import shortcuts
        for link in shortcuts.install() if a.install else shortcuts.uninstall() or ():
            print("made", link)
        return 0

    if a.view == "hand":                           # stays small: no graphics, no world
        LOGS.mkdir(exist_ok=True)
        logging.basicConfig(filename=LOGS / "hand.log", level=logging.INFO, filemode="w", format="%(asctime)s %(message)s")
        from .desktop import hand
        return hand.run(a.hand, a.owner)
    if a.view:
        return _draw(a)
    if a.wallpaper and not a.host and not (a.saves / "host.json").exists():
        return _keep(a)

    from .app import Viewer, setup_logging
    from .desktop.link import RemoteSession
    from .session import Session
    setup_logging()
    if not (a.new or a.world or a.seed is not None) and (a.wallpaper or not a.hidden):
        running = RemoteSession.join(a.saves, "visitor" if a.wallpaper else "window")
        if running and a.wallpaper:                # started twice: just make sure it can be seen
            running.ask("wallpaper", True)
            time.sleep(1)
            running.close()
            return 0
        if running:
            return _watch(running, Settings.load(), a)
    if a.wallpaper and not a.host:                 # a note was left by a host that is gone
        return _keep(a)
    settings = Settings.load()
    if not SETTINGS_FILE.exists():
        settings.save()
    if a.size:
        settings.world_size = a.size
    if a.speed is not None:
        settings.speed = a.speed
    if a.model:
        settings.ai_model = a.model
    if a.no_ai:
        settings.ai_enabled = False
    settings.clean()
    session = viewer = desk = None
    try:
        if a.new or a.seed is not None:
            session = Session.create(settings, a.saves, a.seed)
        elif a.world:
            folder = next((w for w in list_worlds(a.saves) if w.name == a.world.lower()), None)
            if folder is None:
                print(f"No world called {a.world}. Use --list to see saved worlds.", file=sys.stderr)
                return 2
            session = Session.open(settings, folder)
        else:
            session = Session.latest(settings, a.saves)
        session.start()
        if a.wallpaper:
            from .desktop import winapi
            from .desktop.host import Host
            winapi.real_pixels()
            host = Host(session, settings, a.saves, always=a.always, tray=not a.hidden)
            try:
                host.run(a.seconds)
            finally:
                host.close()
            return 0
        from .desktop.tray import Desk
        desk = Desk(session.save)                  # saves when Windows shuts down
        desk.start()
        viewer = Viewer(session, settings, a.hidden)
        viewer.run(a.seconds)
        return 0
    except WorldInUse as exc:
        _tell(str(exc), a.hidden)
        return 4 if a.host else 1                  # 4: starting again would not help
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        logging.getLogger("pixel_city").exception("PIXEL CITY stopped")
        if a.host:
            return 5                               # the keeper starts it again
        return _tell(f"PIXEL CITY had to stop: {exc}\n\nDetails are in logs/pixel_city.log", a.hidden)
    finally:
        if desk:
            desk.stop()
        if session:
            session.close()          # the world is saved even if drawing failed
        if viewer and viewer.to_wallpaper:
            subprocess.Popen([sys.executable, "-m", "pixel_city", "--saves", str(a.saves.resolve()), "--world",
                              session.store.folder.name, "--wallpaper"], cwd=ROOT, creationflags=0x08000000)


def _keep(a) -> int:
    LOGS.mkdir(exist_ok=True)
    logging.basicConfig(filename=LOGS / "keeper.log", level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from .desktop import keeper
    code = keeper.keep(sys.argv[1:])
    if code == keeper.CRASHED:
        return _tell("PIXEL CITY crashed several times in a row and was stopped. Your world is safe on disk.\n\n"
                     "Details are in logs/pixel_city.log", a.hidden)
    return code


def _watch(session, settings, a) -> int:
    """A full window onto a world that lives in the wallpaper's process. Closing it changes nothing there."""
    from .app import Viewer
    try:
        Viewer(session, settings, a.hidden).run(a.seconds)
        return 0
    except Exception as exc:
        logging.getLogger("pixel_city").exception("the window stopped")
        return _tell(f"The window had to close: {exc}\n\nYour world is safe and goes on.", a.hidden)
    finally:
        session.close()


def _draw(a) -> int:
    from .app import setup_logging
    from .desktop.link import RemoteSession
    setup_logging(a.view)
    session = RemoteSession.join(a.saves, a.view)
    if session is None:
        return 1
    if a.view == "window":
        return _watch(session, Settings.load(), a)
    from .desktop import wall
    from .desktop.winapi import Rect
    fps, pixel, shadow, bubbles = (int(n) for n in a.look.split(","))
    try:
        return wall.run(session, Rect(*(int(n) for n in a.area.split(","))), fps, pixel, shadow, bool(bubbles),
                        a.turn, a.always, a.hand)
    except Exception:
        logging.getLogger("pixel_city").exception("the wallpaper stopped")
        return 1
    finally:
        session.close()


def _tell(message: str, quiet: bool) -> int:
    print(message, file=sys.stderr)
    if not quiet:
        ctypes.windll.user32.MessageBoxW(None, message, "PIXEL CITY", 0x10)
    return 1


sys.exit(main())
