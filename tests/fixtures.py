from io import BytesIO
from PIL import Image


class FixtureOpenverse:
    """Two queries, a shared URL, a corrupt download and a zero-detection image."""
    fail_all = False
    generation = 0
    calls = []

    def page(self, query, page):
        self.calls.append((query, page))
        if page > 1:
            return [], False
        names = ["shared", "red", "broken", "black"] if query == "screw" else ["shared", "blue", "green", "extra"]
        return [{"url": f"https://fixture.invalid/{self.generation}/{name}", "id": name,
                 "foreign_landing_url": "https://fixture.invalid/source", "creator": "Test photographer",
                 "license": "cc0", "title": name, "source": "fixture"} for name in names], False

    def download(self, url):
        if self.fail_all or url.endswith("broken"):
            return b"not an image"
        name = url.rsplit("/", 1)[-1]
        colors = {"shared": "white", "red": "red", "black": "black", "blue": "blue", "green": "lime", "extra": "yellow"}
        out = BytesIO()
        Image.new("RGB", (200, 120), colors[name]).save(out, format="PNG")
        return out.getvalue()
