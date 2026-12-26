import pytest
from app.services.vision import (
    VisionUnavailableError,
    analyze_image_file,
    get_vision_analyzer,
)


def test_analyze_image_file_missing_raises() -> None:
    with pytest.raises(FileNotFoundError):
        analyze_image_file(object(), "no/existe.jpg")


def test_get_vision_analyzer_raises_without_torch() -> None:
    try:
        import open_clip  # noqa: F401
        import torch  # noqa: F401

        pytest.skip("torch/open_clip instalados; el fallo sin dependencias no aplica")
    except ImportError:
        with pytest.raises(VisionUnavailableError):
            get_vision_analyzer()


def test_labels_are_fixed_and_unique() -> None:
    from app.services.vision import LABELS

    assert len(LABELS) == len(set(LABELS))
    assert "sin daños" in LABELS


def test_analyze_image_file_delegates(tmp_path) -> None:
    image_file = tmp_path / "a.jpg"
    image_file.write_bytes(b"x")
    calls: list[str] = []

    class _RecordingAnalyzer:
        def classify(self, path: str):
            calls.append(path)
            return "ok"

    result = analyze_image_file(_RecordingAnalyzer(), str(image_file))
    assert result == "ok"
    assert calls == [str(image_file)]


def test_verdict_needs_a_clear_advantage_over_clean() -> None:
    from app.services.vision import CLEAN, damage_verdict

    # Ventaja de 0,5: ruido habitual en coches normales.
    label, probability = damage_verdict({CLEAN: 25.0, "roces": 25.5, "óxido": 20.0}, CLEAN)
    assert label == CLEAN
    assert probability > 0.5

    label, probability = damage_verdict({CLEAN: 22.0, "roces": 23.0, "óxido": 27.0}, CLEAN)
    assert label == "óxido"
    assert probability > 0.9


def test_exterior_and_interior_labels_do_not_overlap() -> None:
    from app.services.vision import INTERIOR_LABELS, LABELS

    assert not set(LABELS) & set(INTERIOR_LABELS)
