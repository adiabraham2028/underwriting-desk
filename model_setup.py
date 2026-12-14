"""One-time setup outside the underwriting application. Reads no deal files."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PRODUCT = "Underwriting Desk"
URL = "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf"
EXPECTED = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"


def valid(path):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == EXPECTED


def setup():
    windows = sys.platform == "win32"
    base = Path(os.environ["LOCALAPPDATA"]) if windows else Path.home() / "Library/Application Support"
    folder = base / PRODUCT / "Models"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = folder / "qwen35.gguf"
    if valid(destination):
        print("The installed model passed verification.")
        return
    if destination.exists() or destination.is_symlink():
        raise SystemExit("The existing model did not pass verification. Move it out of Models before retrying.")
    curl = Path(os.environ["SystemRoot"]) / "System32/curl.exe" if windows else Path("/usr/bin/curl")
    print("Downloading the pinned Qwen3.5 4B CPU model (2.74 GB) from Hugging Face.", flush=True)
    fd, temp = tempfile.mkstemp(dir=folder, suffix=".part")
    os.close(fd)
    try:
        subprocess.run([curl, "-q", "-fL", "--proto", "=https", "--proto-redir", "=https",
                        "--retry", "3", "--connect-timeout", "30", "--output", temp, URL], check=True)
        if not valid(Path(temp)):
            raise SystemExit("The model failed SHA-256 verification. Please try again.")
        os.link(temp, destination)
        print("Model verified. You can open the app offline.")
    finally:
        Path(temp).unlink(missing_ok=True)


if __name__ == "__main__":
    setup()
