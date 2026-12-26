import hashlib

import httpx
import pytest

from paper_repro.assets import obtain, remote_file, safe_path, verify_file


def test_download_only_promotes_verified_bytes(tmp_path):
    body = b"checkpoint"
    digest = hashlib.sha256(body).hexdigest()
    spec = {"size": len(body), "digest": digest, "url": "https://huggingface.co/file", "path": "model.safetensors"}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"x" * len(body)))) as client:
        with pytest.raises(RuntimeError, match="下载校验失败"):
            obtain(client, tmp_path, spec)
    assert not list(tmp_path.iterdir())
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body))) as client:
        assert obtain(client, tmp_path, spec).read_bytes() == body
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("cache should avoid transfer"))) as client:
        assert verify_file(obtain(client, tmp_path, spec), spec)


def test_remote_checks_pinned_hub_snapshot_and_detects_corruption(tmp_path, monkeypatch, capsys):
    body = b"hello"
    git_blob = hashlib.sha1(b"blob 5\0hello").hexdigest()
    spec = {"size": 5, "digest": git_blob, "path": "config.json"}
    asset = {"kind": "model", "repo": "owner/test", "revision": "a" * 40}
    hub = tmp_path / "hub"
    cached = hub / "models--owner--test" / "snapshots" / asset["revision"] / spec["path"]
    cached.parent.mkdir(parents=True)
    cached.write_bytes(body)
    monkeypatch.setenv("HF_HUB_CACHE", str(hub))
    root = tmp_path / "assets"
    remote_file("probe", root, asset, spec, "transfer.part")
    assert "hub_cache" in capsys.readouterr().out
    remote_file("probe", root, asset, spec, "transfer.part")
    assert "project_cache" in capsys.readouterr().out
    (root / "config.json").write_bytes(b"wrong")
    remote_file("probe", root, asset, spec, "transfer.part")
    assert "hub_cache" in capsys.readouterr().out
    (root / "transfer.part").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="upstream digest"):
        remote_file("commit", root, asset, spec, "transfer.part")
    assert (root / "config.json").read_bytes() == body


@pytest.mark.parametrize("path", ["../config.json", "/model.bin", "x/../../model", "x\\a", "x:stream"])
def test_asset_paths_cannot_escape_cache(path):
    with pytest.raises(ValueError):
        safe_path(path)
