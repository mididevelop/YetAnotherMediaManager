"""The captioner's model on the GPU: a ``llama-server`` process run by the upscale agent.

The agent starts llama.cpp's server (Vulkan build, no PyTorch/ROCm) when a request needs
the model, keeps it for :attr:`LlamaSettings.idle` seconds after the last one and ends it
before Upscayl or Video2X use the GPU, so the graphics memory is theirs. The server
listens on a free port of localhost only and is reached through the agent.
"""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Self

from yamm.apps.upscaler.runner import UpscaleError, resolve_binary
from yamm.shared.config import resolve_path
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: seconds the model stays loaded after its last answer (``LlamaIdle``)
DEFAULT_IDLE = 300.0
#: tokens of request and answer together (``LlamaContext``)
DEFAULT_CONTEXT = 8192
#: seconds loading the model may take, and one answer
START_TIMEOUT = 120.0
ANSWER_TIMEOUT = 180.0
#: seconds between two looks at a starting server
START_POLL = 0.2

# the server is on localhost: never through a proxy of the system
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LlamaError(UpscaleError):
    """Raised when llama.cpp cannot be started or gives no answer."""


@dataclass(frozen=True, slots=True)
class LlamaSettings:
    """Program and model files, from the agent's ``<Captions>`` section."""

    #: Hugging Face id of the model the files were made from (``Model``); clients with
    #: another one configured do not use the agent
    model: str
    #: ``llama-server`` (``LlamaBinary``)
    binary: Path
    #: weights and image part as GGUF (``LlamaModel``, ``LlamaProjector``)
    weights: Path
    projector: Path
    #: llama.cpp's name of the GPU, e.g. ``Vulkan0`` (``LlamaDevice``; ``None``: its choice)
    device: str | None = None
    idle: float = DEFAULT_IDLE
    context: int = DEFAULT_CONTEXT

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self | None:
        """Build the settings; ``None`` without ``LlamaModel`` (the agent only upscales)."""
        section: dict[str, Any] = config.get("Captions", {})
        if not (weights := section.get("LlamaModel")):
            return None
        for key in ("Model", "LlamaProjector"):
            if not section.get(key):
                raise ValueError(f"<Captions> LlamaModel needs {key} too")
        # a bare name is looked up on PATH, as for the other programs
        binary = Path(section.get("LlamaBinary", "llama-server"))
        device = section.get("LlamaDevice")
        return cls(
            model=str(section["Model"]),
            binary=binary if binary.parent == Path() else resolve_path(config, binary),
            weights=resolve_path(config, weights),
            projector=resolve_path(config, section["LlamaProjector"]),
            device=str(device) if device else None,
            idle=max(0.0, float(section.get("LlamaIdle", DEFAULT_IDLE))),
            context=max(1024, int(section.get("LlamaContext", DEFAULT_CONTEXT))),
        )

    def problem(self) -> str | None:
        """Return why the model cannot run here (``None``: it can; blocking)."""
        try:
            resolve_binary(self.binary)
        except UpscaleError as exc:
            return f"llama.cpp: {exc} (<Captions> LlamaBinary)"
        if self.binary.suffix.lower() == ".exe" and sys.platform != "win32":
            return "llama.cpp: a Windows program needs the agent natively on Windows"
        for path in (self.weights, self.projector):
            if not path.is_file():
                return f"llama.cpp: model file not found: {path}"
        return None

    def to_args(self, port: int) -> list[str]:
        """Return the command line of the server on ``port``."""
        return [
            str(resolve_binary(self.binary)),
            "-m", str(self.weights),
            "--mmproj", str(self.projector),
            "-ngl", "99",
            "-c", str(self.context),
            "-np", "1",
            "--host", "127.0.0.1",
            "--port", str(port),
            *(["--device", self.device] if self.device else []),
        ]  # fmt: skip


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """One question to the model, with an image (base64, PNG or JPEG) or without."""

    text: str
    max_tokens: int
    image: str | None = None
    #: 0: always the most likely answer
    temperature: float = 0.0
    top_p: float = 1.0

    def payload(self) -> dict[str, Any]:
        """Return the body for llama-server's OpenAI-like API."""
        content: list[dict[str, Any]] = [{"type": "text", "text": self.text}]
        if self.image is not None:
            # the type is only a label, llama.cpp looks at the data
            url = f"data:image/png;base64,{self.image}"
            content.insert(0, {"type": "image_url", "image_url": {"url": url}})
        return {
            "messages": [{"role": "user", "content": content}],
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "cache_prompt": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }


@dataclass(frozen=True, slots=True)
class ChatAnswer:
    """The model's answer and how many tokens it has."""

    text: str
    tokens: int


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LlamaServer:
    """A ``llama-server`` started on demand (all methods block; safe between threads)."""

    def __init__(self, settings: LlamaSettings) -> None:
        """Keep the settings (nothing is started yet)."""
        self.settings = settings
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._output: IO[bytes] | None = None
        self._url = ""
        self._key = ""
        #: when the last answer was given (``time.monotonic``)
        self.last_used = 0.0

    @property
    def running(self) -> bool:
        """Whether the server process is alive."""
        return self._process is not None and self._process.poll() is None

    def chat(self, request: ChatRequest) -> ChatAnswer:
        """Return the answer to ``request``; start the server first if needed."""
        with self._lock:
            if not self.running:
                self._start()
            try:
                answer = self._post("/v1/chat/completions", request.payload(), ANSWER_TIMEOUT)
                text = answer["choices"][0]["message"]["content"]
                tokens = int(answer.get("usage", {}).get("completion_tokens", 0))
            except urllib.error.HTTPError as exc:  # e.g. more tokens than the context holds
                detail = exc.read().decode(errors="replace")[:300]
                raise LlamaError(f"llama-server: HTTP {exc.code} {detail}") from exc
            except (OSError, ValueError, LookupError, TypeError) as exc:
                self._stop()  # crashed or stuck: the next request starts it afresh
                raise LlamaError(f"llama-server gave no answer: {exc}") from exc
            finally:
                self.last_used = time.monotonic()
            return ChatAnswer(str(text or ""), tokens)

    def stop(self) -> None:
        """End the server, if it runs, and free the graphics memory."""
        with self._lock:
            self._stop()

    def stop_if_idle(self) -> None:
        """End the server if the last answer is older than the idle time."""
        with self._lock:
            if self.running and time.monotonic() - self.last_used >= self.settings.idle:
                self._stop()

    def _start(self) -> None:
        if problem := self.settings.problem():
            raise LlamaError(problem)
        self._stop()  # what a crashed server left behind
        port = _free_port()
        self._url, self._key = f"http://127.0.0.1:{port}", secrets.token_urlsafe(24)
        self._output = tempfile.TemporaryFile()
        started = time.monotonic()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            self._process = subprocess.Popen(
                self.settings.to_args(port),
                stdin=subprocess.DEVNULL,
                stdout=self._output,
                stderr=subprocess.STDOUT,
                env={**os.environ, "LLAMA_API_KEY": self._key},
                creationflags=flags,
            )
            _end_with_this_process(self._process)
            self._wait_until_ready(started + START_TIMEOUT)
        except OSError as exc:
            self._stop()
            raise LlamaError(f"llama-server does not start: {exc}") from exc
        except BaseException:
            self._stop()
            raise
        log.info(
            "llama-server with %s ready after %.1f s",
            self.settings.weights.name,
            time.monotonic() - started,
        )

    def _wait_until_ready(self, deadline: float) -> None:
        while self.running:
            try:
                with _OPENER.open(f"{self._url}/health", timeout=5):
                    return
            except OSError:  # not listening yet, or 503 while the model loads
                pass
            if time.monotonic() > deadline:
                raise LlamaError(f"llama-server not ready in time: {self._last_line()}")
            time.sleep(START_POLL)
        raise LlamaError(f"llama-server ended while starting: {self._last_line()}")

    def _last_line(self) -> str:
        if self._output is None:
            return "no output"
        self._output.seek(0)
        lines = self._output.read().decode(errors="replace").split("\n")
        return next((ln.strip()[:300] for ln in reversed(lines) if ln.strip()), "no output")

    def _post(self, path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        request = urllib.request.Request(
            self._url + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"},
        )
        with _OPENER.open(request, timeout=timeout) as response:
            return json.load(response)

    def _stop(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            if process.poll() is None:
                log.info("ending llama-server")
            process.kill()  # it keeps nothing that would need an orderly end
            process.wait()
        if self._output is not None:
            self._output.close()
            self._output = None


_job_handle: int | None = None


def _end_with_this_process(process: subprocess.Popen[bytes]) -> None:
    """Let Windows end ``process`` with the agent, however the agent ends.

    The documented way to restart the agent kills its process; without this the server
    would stay behind and hold the graphics memory. The handle of the job object is never
    closed: Windows closes it with the agent and then ends what belongs to the job.
    """
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    extended_limit_information = 9
    kill_on_job_close = 0x2000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    global _job_handle
    if _job_handle is None:
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = kill_on_job_close
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle or not kernel32.SetInformationJobObject(
            handle, extended_limit_information, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            log.warning("no job object for llama-server: error %d", ctypes.get_last_error())
            return
        _job_handle = handle
    process_handle = int(process._handle)  # pyright: ignore[reportAttributeAccessIssue]
    if not kernel32.AssignProcessToJobObject(_job_handle, process_handle):
        log.warning("llama-server may outlive the agent: error %d", ctypes.get_last_error())
