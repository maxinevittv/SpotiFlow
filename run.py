"""One-command launcher for SpotiFlow."""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from app.config import load_config
from app.main import app


def _open_browser(url: str) -> None:
    time.sleep(1.1)
    webbrowser.open(url)


if __name__ == "__main__":
    cfg = load_config()
    url = f"http://127.0.0.1:{cfg.port}"
    print(f"SpotiFlow startuje pod adresem: {url}")
    print("Nie zamykaj tego okna podczas korzystania z aplikacji.")
    print("Aby zakonczyc, zamknij to okno lub nacisnij Ctrl+C.")
    threading.Thread(target=_open_browser, args=(url,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=cfg.port, reload=False)