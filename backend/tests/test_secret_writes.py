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
