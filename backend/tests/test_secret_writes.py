import multiprocessing
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from snowlit import secret_store


def test_parallel_secret_changes_preserve_all_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    original = secret_store._read_file
    start = Barrier(6)

    def slow_read():
        current = original()
        time.sleep(0.015)
        return current

    monkeypatch.setattr(secret_store, "_read_file", slow_read)

    def write(i):
        start.wait(timeout=5)
        secret_store.set(str(i), str(i))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(write, range(6)))
    assert original() == {str(i): str(i) for i in range(6)}
    assert list(tmp_path.glob("*.tmp")) == []


def _write_in_process(start, key):
    read = secret_store._read_file

    def slow_read():
        values = read()
        time.sleep(0.05)
        return values

    secret_store._read_file = slow_read
    start.wait(timeout=10)
    secret_store.set(key, key)


def test_two_processes_can_share_the_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Barrier(2)
    writers = [ctx.Process(target=_write_in_process, args=(start, key)) for key in ("first", "second")]
    for writer in writers:
        writer.start()
    try:
        for writer in writers:
            writer.join(15)
            assert writer.exitcode == 0
    finally:
        for writer in writers:
            if writer.is_alive():
                writer.terminate()
                writer.join()
    assert secret_store._read_file() == {"first": "first", "second": "second"}


def test_secret_replace_retries_a_transient_sharing_error(tmp_path, monkeypatch):
    from snowlit import storage
    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    secret_store.set("key", "old")
    replace = storage.os.replace
    attempts = []
    def busy_once(src, dst):
        attempts.append(dst)
        if len(attempts) == 1:
            raise PermissionError("busy reader")
        return replace(src, dst)
    monkeypatch.setattr(storage, "RETRY_DELAYS", (0,))
    monkeypatch.setattr(storage.os, "replace", busy_once)
    secret_store.set("key", "new")
    assert len(attempts) == 2 and secret_store.get("key") == "new"


def test_secret_read_retries_a_transient_sharing_error(tmp_path, monkeypatch):
    from pathlib import Path
    from snowlit import storage

    monkeypatch.setenv("SNOWLIT_CONFIG", str(tmp_path / "config.json"))
    secret_store.set("key", "saved")
    read = Path.read_text
    attempts = []

    def busy_once(path, **kwargs):
        attempts.append(path)
        if len(attempts) == 1:
            raise PermissionError("busy writer")
        return read(path, **kwargs)

    monkeypatch.setattr(storage, "RETRY_DELAYS", (0,))
    monkeypatch.setattr(Path, "read_text", busy_once)
    assert secret_store.get("key") == "saved" and len(attempts) == 2
