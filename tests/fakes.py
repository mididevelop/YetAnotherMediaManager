"""Test doubles shared by API and browser tests."""

import stat
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from yamm.apps.duplicate_finder.models import EMBEDDING_DIM
from yamm.apps.semantic_search.encoder import DEFAULT_MODEL
from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM

if TYPE_CHECKING:
    from PIL.Image import Image

    from yamm.apps.captioner.model import Caption
    from yamm.apps.semantic_search.settings import SearchSettings


class FakeCNN:
    """Files sharing the first letter of their name get identical embeddings."""

    def encode_images(self, image_dir: Path, recursive: bool = False) -> dict[str, object]:
        files = sorted(p for p in Path(image_dir).rglob("*.png"))
        return {str(p.relative_to(image_dir)): self._vec(p.name[0]) for p in files}

    def encode_image(self, image_file: Path) -> object:
        return self._vec(Path(image_file).name[0])

    @staticmethod
    def _vec(letter: str) -> object:
        import numpy as np

        vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
        vec[ord(letter) % EMBEDDING_DIM] = 1.0
        return vec

    def find_duplicates(self, encoding_map: dict[str, object], **_: object) -> dict:
        return {
            name: [
                (other, 1.0)
                for other, v in encoding_map.items()
                if other != name and (v == vec).all()
            ]
            for name, vec in encoding_map.items()
        }


class FakeEncoder:
    """Semantic search without a model: an image is its dominant colour channel.

    Images get the unit vector of channel 0 (red), 1 (green) or 2 (blue); the texts
    ``red``, ``green`` and ``blue`` hit them exactly, any other text gets channel 3.
    """

    COLOURS = ("red", "green", "blue")

    def __init__(self, settings: SearchSettings | None = None) -> None:
        """Take the model name of ``settings`` (default: SigLIP 2 base)."""
        self.model_name = settings.model if settings is not None else DEFAULT_MODEL
        #: number of images and of texts (in batches) encoded
        self.encoded = self.texts_encoded = 0

    def encode_images(self, images: Sequence[Image]) -> list[list[float]]:
        self.encoded += len(images)
        vectors = []
        for image in images:
            pixel = image.resize((1, 1)).getpixel((0, 0))
            vectors.append(self._vec(max(range(3), key=lambda c: pixel[c])))
        return vectors

    def encode_text(self, text: str) -> list[float]:
        return self._vec(self.COLOURS.index(text.lower()) if text.lower() in self.COLOURS else 3)

    def encode_texts(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts_encoded += len(texts)
        return [self.encode_text(text) for text in texts]

    @staticmethod
    def _vec(index: int) -> list[float]:
        vec = [0.0] * CLIP_EMBEDDING_DIM
        vec[index] = 1.0
        return vec


class FakeCaptioner:
    """Captioner without a model: names the dominant colour channel, remembers the hints."""

    COLOURS = ("Rot", "Grün", "Blau")
    model_name = "fake/vlm"

    def __init__(self, settings: object = None) -> None:
        #: prompt hints handed over, one per described image
        self.hints: list[str | None] = []
        #: sizes of the sheets shown when asked for topic names
        self.sheets: list[tuple[int, int]] = []
        #: per prompt rewritten: the size of the image shown and whether drawn
        self.rewrites: list[tuple[tuple[int, int] | None, bool]] = []

    def describe(self, image: Image, hint: str | None = None) -> Caption:
        from yamm.apps.captioner.model import Caption

        self.hints.append(hint)
        pixel = image.resize((1, 1)).getpixel((0, 0))
        colour = self.COLOURS[max(range(3), key=lambda c: pixel[c])]
        return Caption(colour, f"Ein {colour.lower()}es Bild.")

    def rewrite(
        self, instruction: str, text: str, image: Image | None = None, sample: bool = False
    ) -> str:
        """Return the text in capitals, so a conversion is recognisable.

        Remembers the image size shown (or ``None``) and whether the answer was drawn.
        """
        self.rewrites.append((image.size if image is not None else None, sample))
        return text.upper()

    def ask(self, image: Image, question: str) -> str:
        """Choose the tag named like the dominant colour from the offered list, if any.

        Asked for titles (topic names) it names all colours, whatever is shown.
        """
        if "Tags:" not in question:
            self.sheets.append(image.size)
            return (
                "1. Green\n2. „Blue“\n- red\nEin ganzer Satz, der viel zu lang für einen Titel ist."
            )
        pixel = image.resize((1, 1)).getpixel((0, 0))
        colour = self.COLOURS[max(range(3), key=lambda c: pixel[c])]
        offered = [t.strip() for t in question.rsplit("Tags:", 1)[-1].split(";")]
        return "; ".join(t for t in offered if t.lower().endswith(colour.lower())) or "keine"


def write_fake_upscayl(directory: Path) -> Path:
    """Write an executable mimicking ``upscayl-bin`` (Pillow resize by ``-s``).

    Inputs whose name contains ``broken`` fail with exit code 1 and a message on stderr.
    """
    script = directory / "upscayl-bin"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from PIL import Image\n"
        "a = dict(zip(sys.argv[1::2], sys.argv[2::2]))\n"
        "if 'broken' in a['-i']:\n"
        "    sys.exit('decode image failed')\n"
        "img = Image.open(a['-i'])\n"
        "s = int(a['-s'])\n"
        "img.resize((img.width * s, img.height * s)).save(a['-o'])\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def write_fake_video2x(directory: Path) -> Path:
    """Write an executable mimicking ``video2x`` (PyAV: every frame enlarged by ``-s``).

    It prints ``frame=n/total`` progress and the success line, and ends with exit code 9
    like ``video2x.exe`` called from WSL. Like Video2X 6.4 it loses the last two frames of
    a video with reordered frames (B-frames). Inputs whose name contains ``broken`` fail with
    exit code 1 and an error line; inputs named ``slow*`` wait a second per frame.
    """
    script = directory / "video2x"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys, time\n"
        "from fractions import Fraction\n"
        "import av\n"
        "a = dict(zip(sys.argv[1::2], sys.argv[2::2]))\n"
        "if 'broken' in a['-i']:\n"
        "    print('[error] Could not open input file', flush=True)\n"
        "    sys.exit(1)\n"
        "s = int(a['-s'])\n"
        "slow = 'slow' in a['-i'].rsplit('/', 1)[-1]\n"
        "with av.open(a['-i']) as src:\n"
        "    v = src.streams.video[0]\n"
        "    total = v.frames or 0\n"
        "    frames = list(src.decode(v))\n"
        "    if v.codec_context.has_b_frames:\n"
        "        del frames[-2:]\n"
        "total = total or len(frames)\n"
        "with av.open(a['-o'], 'w', format='matroska') as out:\n"
        "    o = out.add_stream('libx264', rate=Fraction(25))\n"
        "    c = o.cctx\n"
        "    c.width, c.height, c.pix_fmt = frames[0].width * s, frames[0].height * s, 'yuv420p'\n"
        "    for n, f in enumerate(frames, 1):\n"
        "        g = f.reformat(width=c.width, height=c.height, format='yuv420p')\n"
        "        g.pts = n - 1\n"
        "        out.mux(o.encode(g))\n"
        "        print(f'\\rframe={n}/{total} ({100 * n / total:.2f}%)', end='', flush=True)\n"
        "        if slow:\n"
        "            time.sleep(1)\n"
        "    out.mux(o.encode(None))\n"
        "print('\\n[info] Video processed successfully', flush=True)\n"
        "sys.exit(9)\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def write_fake_llama_server(folder: Path) -> Path:
    """Write an executable answering like ``llama-server`` and return its path.

    Every start adds a line to ``starts`` in ``folder``. The answer repeats the text of
    the question with the size of the image data and the temperature; ``die`` ends the
    process without an answer, ``too long`` gets HTTP 400. Files called ``broken.gguf``
    end it while starting.
    """
    script = folder / "fake-llama-server"
    script.write_text(
        f"""#!{sys.executable}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

args = sys.argv[1:]
with open({str(folder / "starts")!r}, "a") as starts:
    starts.write(f"{{os.getpid()}} {{' '.join(args)}}\\n")
if Path(args[args.index("-m") + 1]).name == "broken.gguf":
    print("error loading model: broken")
    sys.exit(1)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, {{"status": "ok"}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers["Authorization"] != "Bearer " + os.environ["LLAMA_API_KEY"]:
            return self.reply(401, {{}})
        *images, text = body["messages"][0]["content"]
        if text["text"] == "die":
            os._exit(3)
        if text["text"] == "too long":
            return self.reply(400, {{"error": "exceeds the context size"}})
        size = len(images[0]["image_url"]["url"]) if images else 0
        answer = f"{{text['text']}}|{{size > 0}}|{{body['temperature']}}"
        self.reply(200, {{
            "choices": [{{"message": {{"content": answer}}}}],
            "usage": {{"completion_tokens": 7}},
        }})


HTTPServer(("127.0.0.1", int(args[args.index("--port") + 1])), Handler).serve_forever()
"""
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script
