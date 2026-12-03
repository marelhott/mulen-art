"""Hand-over of photos from the PixelFinder macOS app into the open studio page.

The signed-in page opens a short-lived ticket; PixelFinder, which has no session cookie, uploads into it
with the ticket token as its only credential. Everything lives in memory (the gateway is one container).
"""

import io
import re
import secrets
import threading
import time
import unicodedata

from fastapi import HTTPException, Request, Response
from PIL import Image

# The only requests allowed without signing in; each one also needs a live token.
PUBLIC_UPLOAD = re.compile(r"/pick/[A-Za-z0-9_-]+/(file|done|cancel)")
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,64}")
TTL_SECONDS = 15 * 60
MAX_TICKETS = 4
MAX_FILES = 20
MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_TOTAL_BYTES = 80 * 1024 * 1024
TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


class PickerStore:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.tickets = {}

    def _expire(self):
        now = self.clock()
        for token in [t for t, ticket in self.tickets.items() if now - ticket["created"] > TTL_SECONDS]:
            del self.tickets[token]

    def _get(self, token, *, waiting=False):
        self._expire()
        ticket = self.tickets.get(token)
        if ticket is None or (waiting and ticket["state"] != "waiting"):
            raise HTTPException(404, "Výběr už neplatí. Spusť ho v Mulen Art znovu.")
        return ticket

    def create(self, token=None):
        """The page makes the token itself, so it can launch the app before this request returns."""
        token = token or secrets.token_urlsafe(32)
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise HTTPException(422, "Neplatný token")
        with self.lock:
            self._expire()
            while len(self.tickets) >= MAX_TICKETS:
                del self.tickets[next(iter(self.tickets))]
            if token in self.tickets:
                raise HTTPException(409, "Token už existuje")
            self.tickets[token] = {"created": self.clock(), "state": "waiting", "files": []}
            return token

    def check_open(self, token):
        with self.lock:
            self._get(token, waiting=True)

    def add(self, token, name, data):
        try:
            with Image.open(io.BytesIO(data)) as image:
                kind = TYPES[image.format]
                image.verify()
        except Exception as exc:
            raise HTTPException(422, "Soubor není obrázek JPEG, PNG ani WebP.") from exc
        name = re.sub(r"[^\w .()-]", "_", unicodedata.normalize("NFC", name))  # macOS names arrive decomposed
        name = name.strip()[-120:] or "foto.jpg"
        with self.lock:
            files = self._get(token, waiting=True)["files"]
            total = sum(len(f["data"]) for t in self.tickets.values() for f in t["files"])
            if len(files) >= MAX_FILES or total + len(data) > MAX_TOTAL_BYTES:
                raise HTTPException(413, f"Najednou lze poslat nejvýš {MAX_FILES} obrázků.")
            files.append({"name": name, "type": kind, "data": data})

    def finish(self, token, state):
        with self.lock:
            ticket = self._get(token, waiting=True)
            ticket["state"] = state
            if state == "cancelled":
                ticket["files"] = []

    def status(self, token):
        with self.lock:
            ticket = self._get(token)
            return {"state": ticket["state"], "files": [{"name": f["name"], "type": f["type"]} for f in ticket["files"]]}

    def file(self, token, index):
        with self.lock:
            files = self._get(token)["files"]
            if not 0 <= index < len(files):
                raise HTTPException(404, "Obrázek nenalezen")
            return files[index]

    def drop(self, token):
        with self.lock:
            self.tickets.pop(token, None)


def register(app, store=None):
    store = store or PickerStore()

    @app.post("/api/picker")
    def picker_open(payload: dict | None = None):
        return {"token": store.create((payload or {}).get("token"))}

    @app.get("/api/picker/{token}")
    def picker_status(token: str):
        return store.status(token)

    @app.get("/api/picker/{token}/files/{index}")
    def picker_file(token: str, index: int):
        item = store.file(token, index)
        return Response(item["data"], media_type=item["type"])

    @app.delete("/api/picker/{token}")
    def picker_drop(token: str):
        store.drop(token)
        return {"ok": True}

    @app.post("/pick/{token}/file")
    async def picker_upload(token: str, request: Request, name: str = "foto.jpg"):
        store.check_open(token)  # refuse unknown tokens before reading any body
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_FILE_BYTES:
                raise HTTPException(413, "Obrázek je příliš velký.")
        store.add(token, name, bytes(data))
        return {"ok": True}

    @app.post("/pick/{token}/done")
    def picker_done(token: str):
        store.finish(token, "done")
        return {"ok": True}

    @app.post("/pick/{token}/cancel")
    def picker_cancel(token: str):
        store.finish(token, "cancelled")
        return {"ok": True}

    return store
