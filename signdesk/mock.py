"""Explicitly simulated responses for offline demos and tests. Never calls the network."""
from .client import Canceled


class MockClient:
    mode = "demo"

    def __init__(self, delay=0.15):
        self.delay = delay

    def _step(self, cancel, progress):
        progress("in_progress")
        if cancel.wait(self.delay):
            raise Canceled()

    def avatars(self):
        return [
            {"id": "v2-subject-1", "name": "Avatar 1"},
            {"id": "v2-subject-2", "name": "Avatar 2"},
            {"id": "v2-subject-3", "name": "Avatar 3"},
        ]

    def models(self):
        return {"data": [{"id": m} for m in ("iris.5.glance", "slg.3.md", "asr.1")]}

    def usage(self):
        return {"demo": True}

    def recognize(self, data, mime, *, kind="asl", model="iris.5.glance", hint="",
                  cancel, progress, on_job=None, sample=None):
        self._step(cancel, progress)
        if kind == "speech":
            text = "Welcome. Please take a seat. I will come and get you when we are ready."
            used = "asr.1"
        else:
            text = sample or "Hello, I am here to check in. I communicate in ASL."
            used = model
        return {"text": text, "segments": [], "confidence": None, "model": used, "usage": None}

    def generate(self, text, *, avatar=None, cancel, progress, on_job=None):
        self._step(cancel, progress)
        return {"segments": [], "model": "slg.3.md", "usage": None, "has_video": False,
                "demo_note": "Demo mode: this is sample text only. A live API key generates the signing avatar video."}

    def video_url(self, job_id):
        raise ValueError("Demo mode does not produce signing videos.")

    def speak(self, text, cancel=None):
        return None
