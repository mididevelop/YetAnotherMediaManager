from pathlib import Path

import pytest

from yamm.shared.media import PathNotAllowedError, move_to_trash, resolve_allowed, resolve_image


def test_resolve_allowed_blocks_traversal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    assert resolve_allowed(root / "a.png", (root,)) == (root / "a.png").resolve()
    with pytest.raises(PathNotAllowedError):
        resolve_allowed(root / ".." / "secret.png", (root,))


def test_resolve_allowed_blocks_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(tmp_path)
    with pytest.raises(PathNotAllowedError):
        resolve_allowed(root / "link" / "x.png", (root,))


def test_resolve_image_requires_image_file(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("x")
    with pytest.raises(FileNotFoundError):
        resolve_image(tmp_path / "notes.txt", (tmp_path,))


def test_move_to_trash_never_overwrites(tmp_path: Path) -> None:
    trash = tmp_path / "trash"
    targets = []
    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()
        src = tmp_path / sub / "img.png"
        src.write_bytes(sub.encode())
        targets.append(move_to_trash(src, trash))
    assert [t.name for t in targets] == ["img.png", "img_1.png"]
    assert [t.read_bytes() for t in targets] == [b"a", b"b"]


def test_list_dirs_counts_images_and_children(tmp_path: Path) -> None:
    from yamm.shared.media import list_dirs, list_images

    (tmp_path / "b" / "deep").mkdir(parents=True)
    (tmp_path / "A").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "A" / "x.JPG").write_bytes(b"")
    (tmp_path / "A" / "notes.txt").write_text("")
    (tmp_path / "top.png").write_bytes(b"")

    entries = list_dirs(tmp_path)
    assert [(e.name, e.image_count, e.has_children) for e in entries] == [
        ("A", 1, False),
        ("b", 0, True),
    ]
    assert [p.name for p in list_images(tmp_path)] == ["top.png"]


def test_roots_from_config_prefers_app_section() -> None:
    from yamm.shared.media import roots_from_config

    config = {"Media": {"Root": ["/m1", "/m2"]}, "App": {"Root": "/own"}}
    assert roots_from_config(config, "App") == (Path("/own"),)
    assert roots_from_config(config, "Other") == (Path("/m1"), Path("/m2"))
    assert roots_from_config({}, "App") == (Path.home(),)
