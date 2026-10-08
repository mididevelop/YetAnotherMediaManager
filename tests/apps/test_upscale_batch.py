from pathlib import Path

import pytest
from PIL import Image

from tests.fakes import write_fake_upscayl
from yamm.apps.upscaler import (
    ItemStatus,
    UpscalerSettings,
    cli,
    collect_inputs,
    plan_batch,
    run_batch,
    run_batch_async,
)


def _image(path: Path, size: tuple[int, int] = (20, 10)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, "green").save(path)
    return path


@pytest.fixture
def settings(tmp_path: Path) -> UpscalerSettings:
    return UpscalerSettings(
        section={"Binary": str(write_fake_upscayl(tmp_path)), "Scale": "2"},
        output_dir=tmp_path / "out",
    )


def test_settings_from_config(tmp_path: Path) -> None:
    config = {
        "_base_dir": str(tmp_path),
        "Upscaler": {"Model": "m", "OutputDir": "var/up", "Timeout": "30"},
    }
    s = UpscalerSettings.from_config(config)
    assert (s.output_dir, s.timeout, s.defaults.model) == (tmp_path / "var/up", 30.0, "m")
    assert "OutputDir" not in s.section


def test_models_lists_param_files(tmp_path: Path) -> None:
    (tmp_path / "b.param").touch()
    (tmp_path / "a.param").touch()
    (tmp_path / "a.bin").touch()
    assert UpscalerSettings(section={"ModelsDir": str(tmp_path)}).models() == ["a", "b"]
    assert UpscalerSettings().models() == []


def test_collect_inputs(tmp_path: Path) -> None:
    a = _image(tmp_path / "a.png")
    sub = _image(tmp_path / "sub" / "b.jpg")
    (tmp_path / "notes.txt").write_text("x")
    assert collect_inputs([tmp_path]) == [a]
    assert collect_inputs([tmp_path, a], recursive=True) == [a, sub]
    assert collect_inputs([tmp_path / "notes.txt"]) == []


def test_plan_names_skips_and_numbers(tmp_path: Path, settings: UpscalerSettings) -> None:
    a = _image(tmp_path / "x" / "beach.jpg")
    b = _image(tmp_path / "y" / "beach.jpg")
    c = _image(tmp_path / "city.png")
    _image(settings.output_dir / "city_x2.png")

    batch = plan_batch([a, b, c], settings)
    names = [item.output_path.name for item in batch.items]
    assert names == ["beach_x2.png", "beach_x2-2.png", "city_x2.png"]
    assert [i.status for i in batch.items] == [
        ItemStatus.PENDING,
        ItemStatus.PENDING,
        ItemStatus.SKIPPED,
    ]
    assert plan_batch([c], settings, overwrite=True).items[0].status is ItemStatus.PENDING

    webp = plan_batch([c], settings, scale=4, output_format="webp").items[0]
    assert webp.output_path.name == "city_x4.webp"


def test_plan_rejects_invalid_scale(tmp_path: Path, settings: UpscalerSettings) -> None:
    with pytest.raises(ValueError, match="scale"):
        plan_batch([_image(tmp_path / "a.png")], settings, scale=5)


def test_run_batch_records_success_and_failure(tmp_path: Path, settings: UpscalerSettings) -> None:
    ok = _image(tmp_path / "ok.png")
    bad = _image(tmp_path / "broken.png")
    seen: list[str] = []
    batch = run_batch(
        plan_batch([ok, bad], settings), on_item=lambda i: seen.append(i.status.value)
    )

    assert seen == ["done", "failed"]
    counts = batch.count(ItemStatus.DONE), batch.count(ItemStatus.FAILED), batch.finished
    assert counts == (1, 1, 2)
    with Image.open(batch.items[0].output_path) as img:
        assert img.size == (40, 20)
    assert batch.items[1].error == "decode image failed"
    assert batch.items[0].seconds is not None


async def test_run_batch_async(tmp_path: Path, settings: UpscalerSettings) -> None:
    batch = await run_batch_async(plan_batch([_image(tmp_path / "a.png")], settings))
    assert batch.items[0].status is ItemStatus.DONE
    assert batch.current is None


def test_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    binary = write_fake_upscayl(tmp_path)
    conf = tmp_path / "yamm.conf"
    conf.write_text(f'<Upscaler>\n    Binary "{binary}"\n    OutputDir out\n</Upscaler>\n')
    monkeypatch.setenv("YAMM_CONFIG", str(conf))
    pics = tmp_path / "pics"
    _image(pics / "a.png")
    _image(pics / "sub" / "b.png")

    assert cli.main([str(pics), "-r", "-s", "3", "--no-db"]) == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["a_x3.png", "b_x3.png"]
    assert "2 hochskaliert, 0 übersprungen, 0 fehlgeschlagen" in capsys.readouterr().out

    assert cli.main([str(pics), "-r", "-s", "3", "--no-db"]) == 0  # second run skips both
    assert "0 hochskaliert, 2 übersprungen" in capsys.readouterr().out

    _image(pics / "broken.png")
    assert cli.main([str(pics / "broken.png"), "--no-db"]) == 1
    assert cli.main([str(tmp_path / "nothing")]) == 1


def test_plan_beside_the_source(settings: UpscalerSettings, tmp_path: Path) -> None:
    jpeg = _image(tmp_path / "pics" / "a.jpeg")
    tiff = tmp_path / "pics" / "b.tif"
    _image(tmp_path / "pics" / "b.png").rename(tiff)
    other = _image(tmp_path / "elsewhere" / "c.jpg")
    _image(tmp_path / "pics" / "d.webp")
    (tmp_path / "pics" / "d_x2.webp").touch()  # an existing result

    batch = plan_batch(
        [jpeg, tiff, other, tmp_path / "pics" / "d.webp"],
        settings,
        beside={jpeg, tiff, tmp_path / "pics" / "d.webp"},
    )
    planned = [
        (i.output_path.relative_to(tmp_path), i.command.output_format, i.switch_catalog, i.status)
        for i in batch.items
    ]
    assert planned == [
        (Path("pics/a_x2.jpeg"), "jpg", True, ItemStatus.PENDING),  # format of the source
        (Path("pics/b_x2.png"), "png", True, ItemStatus.PENDING),  # Upscayl writes no TIFF
        (Path("out/c_x2.png"), "png", False, ItemStatus.PENDING),  # not beside: output folder
        (Path("pics/d_x2.webp"), "webp", True, ItemStatus.SKIPPED),
    ]
