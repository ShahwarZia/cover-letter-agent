"""For the tests of the API: a client that asks it, and a fake BA behind it.

So no test needs the network.
"""

import base64
import json

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jobsuche_client import JobsucheClient

REF = "10000-1234567890-S"
OTHER_REF = "10000-9876543210-S"


def local_client(app: FastAPI) -> TestClient:
    """Asks ``localhost``. The API refuses ``TestClient``'s own choice, "testserver"."""
    return TestClient(app, base_url="http://localhost")


class FakeBA:
    """Every search finds the same two ads.

    The real ``JobsucheClient`` asks it, so the errors are the real ones too. Change
    ``status``, ``found`` or ``ads`` to get another answer. An ad that isn't in ``ads``
    is gone.
    """

    def __init__(self) -> None:
        self.status = 200
        self.ads = {
            REF: job_ad(REF, "Vue 3 und TypeScript. Sehr gutes Englisch (C2)."),
            OTHER_REF: job_ad(OTHER_REF, "Wir suchen Verstärkung."),
        }
        hits = [json.loads(ad) for ad in self.ads.values()]
        self.found = json.dumps(
            {"maxErgebnisse": 2, "page": 1, "size": 25, "ergebnisliste": hits}
        ).encode()
        self.searches: list[tuple[str, str, int]] = []  # term, place, radius
        self.sizes: list[int] = []  # how many results each search has asked for
        self.broken_term = ""  # only the search for this one gets an error

    def open(self) -> JobsucheClient:
        transport = httpx.MockTransport(self._answer)
        return JobsucheClient(transport=transport, max_retries=0)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/jobs"):
            asked = request.url.params
            self.searches.append((asked["was"], asked["wo"], int(asked["umkreis"])))
            self.sizes.append(int(asked["size"]))
            if asked["was"] == self.broken_term:
                return httpx.Response(503)
            return httpx.Response(self.status, content=self.found)
        ref = base64.b64decode(request.url.path.rpartition("/")[2]).decode()
        if ref not in self.ads:
            return httpx.Response(404)
        return httpx.Response(self.status, content=self.ads[ref])


def job_ad(ref: str, text: str) -> bytes:
    """An ad as the BA sends it."""
    ad = {
        "referenznummer": ref,
        "stellenangebotsTitel": "Softwareentwickler (m/w/d)",
        "firma": "Beispiel GmbH",
        "stellenangebotsart": "ARBEIT",
        "stellenlokationen": [{"adresse": {"ort": "Berlin"}}],
        "stellenangebotsBeschreibung": text,
    }
    return json.dumps(ad).encode()
