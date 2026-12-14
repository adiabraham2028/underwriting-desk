import asyncio
import atexit
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import httpx


class LocalRuntime:

    def __init__(self):
        self.model = Path(os.getenv("DESK_MODEL_PATH", ""))
        self.binary = Path(os.getenv("DESK_LLAMA_SERVER", ""))
        self.lock = asyncio.Lock()
        self.process = None
        self.url = None
        self.idle_handle = None
        self.key = secrets.token_urlsafe(32)
        atexit.register(self.stop)

    @property
    def installed(self):
        return self.model.is_file() and self.binary.is_file()

    def stop(self):
        child = self.process
        if child and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        self.process = None

    def release_idle(self):
        if self.lock.locked():
            self.idle_handle = asyncio.get_running_loop().call_later(60, self.release_idle)
        else:
            self.stop()
            self.idle_handle = None

    async def _start(self, client):
        if not self.installed:
            raise RuntimeError(
                "Local model files are missing. Reinstall the complete desktop package."
            )
        if self.process and self.process.poll() is None:
            return
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "HOME",
                "USERPROFILE",
                "WINDIR",
                "SYSTEMROOT",
                "TEMP",
                "TMP",
                "TMPDIR",
                "LANG",
            }
        }
        env["LLAMA_API_KEY"] = self.key
        args = [
            str(self.binary),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--model",
            str(self.model),
            "--alias",
            "desk",
            "--device",
            "none",
            "--gpu-layers",
            "0",
            "--threads",
            str(min(4, max(1, (os.cpu_count() or 4) - 1))),
            "--ctx-size",
            "3072",
            "--parallel",
            "1",
            "--cache-ram",
            "0",
            "--no-repack",
            "--batch-size",
            "256",
            "--ubatch-size",
            "96",
            "--ctx-checkpoints",
            "0",
            "--no-webui",
            "--offline",
            "--no-warmup",
            "--no-op-offload",
        ]
        self.process = subprocess.Popen(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for _ in range(240):
                if self.process.poll() is not None:
                    raise RuntimeError("The local model stopped unexpectedly during startup.")
                try:
                    if (await client.get(self.url + "/v1/models", timeout=1)).status_code == 200:
                        return
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.2)
            raise TimeoutError("Local model startup timed out.")
        except BaseException:
            self.stop()
            raise

    async def generate(self, system, content, max_tokens, *, schema=None, as_json=False):
        async with self.lock:
            async with httpx.AsyncClient(
                trust_env=False, headers={"Authorization": f"Bearer {self.key}"}, timeout=150
            ) as client:
                await self._start(client)
                if self.idle_handle is not None:
                    self.idle_handle.cancel()
                self.idle_handle = asyncio.get_running_loop().call_later(120, self.release_idle)
                body = {
                    "chat_template_kwargs": {"enable_thinking": False},
                    "model": "desk",
                    "temperature": 0,
                    "seed": 42,
                    "max_tokens": min(1500, max_tokens),
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": content},
                    ],
                }
                if schema is not None:
                    body["response_format"] = {
                        "type": "json_schema",
                        "json_schema": {"name": "response", "schema": schema},
                    }
                elif as_json:
                    body["response_format"] = {"type": "json_object"}
                response = await client.post(self.url + "/v1/chat/completions", json=body)
                if response.status_code in (400, 413, 422):
                    raise ValueError("Local model rejected this request size or structure.")
                if not response.is_success:
                    raise RuntimeError(f"Local inference failed (HTTP {response.status_code}).")
                item = response.json()["choices"][0]
                if item["finish_reason"] != "stop":
                    raise ValueError("The local model did not finish its answer.")
                output = item["message"]["content"]
                return json.loads(output) if as_json or schema is not None else output


runtime = LocalRuntime()
