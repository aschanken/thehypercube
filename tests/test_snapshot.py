"""snapshot.take keeps the same file on disk whatever carries the tar out of the room; no Docker needed."""
import gzip
import io
import tarfile

from hypercube import snapshot


def tar_of(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), 1
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class Room:
    """Answers the hashing commands with a fixed listing and hands back a raw tar stream as bytes."""
    def __init__(self, files, tar_bytes):
        self.files, self.tar_bytes, self.stdin = files, tar_bytes, None
        self.trace = type("T", (), {"emit": lambda *a, **k: {}})()

    def exec(self, cmd, **kw):
        out = ""
        if "sha256sum" in cmd:
            out = "".join(f"{'a' * 64}  {p}\n" for p in self.files)
        elif "-printf" in cmd:
            out = "".join(f"{len(d)}\t644\t{p}\n" for p, d in self.files.items())
        return type("R", (), {"stdout": out, "ok": True})()

    def tar_out(self, cmd, timeout=600, stdin=None):
        assert "gzip" not in cmd and "base64" not in cmd   # the tar travels as binary, uncompressed and unencoded
        self.stdin = stdin
        return self.tar_bytes


def test_the_snapshot_file_is_the_gzipped_tar_and_reads_back(tmp_path):
    files = {"/workspace/a.txt": b"hello\n", "/workspace/b.bin": bytes(range(256)) * 4}
    raw = tar_of({p.lstrip("/"): d for p, d in files.items()})
    room = Room(files, raw)
    snapshot.take(room, ["/workspace"], "before", tmp_path)
    on_disk = (tmp_path / "snapshots" / "before.tar.gz").read_bytes()
    assert on_disk == gzip.compress(raw, 6)
    assert snapshot._tar_map(tmp_path / "snapshots" / "before.tar.gz") == {"/" + p.lstrip("/"): d for p, d in files.items()}
    assert room.stdin == b"\0".join(p.encode() for p in files)


def test_a_room_that_returns_no_tar_leaves_an_empty_snapshot(tmp_path):
    room = Room({"/workspace/a.txt": b"x"}, b"")
    snapshot.take(room, ["/workspace"], "before", tmp_path)
    assert snapshot._tar_map(tmp_path / "snapshots" / "before.tar.gz") == {}
