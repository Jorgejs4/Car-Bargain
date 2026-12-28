import pytest
from app.services.vision import (
    VisionAnalyzer,
    VisionUnavailableError,
    analyze_image_file,
)


def test_analyze_image_file_missing_raises() -> None:
    with pytest.raises(FileNotFoundError):
        analyze_image_file(object(), "no/existe.jpg")


def test_analyzer_without_model_file_is_unavailable(tmp_path) -> None:
    with pytest.raises(VisionUnavailableError):
        VisionAnalyzer(tmp_path / "no-existe.onnx")


def test_saved_vectors_match_the_descriptions() -> None:
    """Cambiar una descripción obliga a regenerar los vectores con el script."""
    from app.services.vision import INTERIOR_LABELS, LABELS, load_label_vectors

    vectors = load_label_vectors()
    assert vectors["exterior"].shape == (len(LABELS), 512)
    assert vectors["interior"].shape == (len(INTERIOR_LABELS), 512)
    assert vectors["scenes"].shape == (4, 512)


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


def test_trained_detector_decides_and_descriptions_name_the_damage() -> None:
    import numpy as np
    from app.services.vision import (
        _EXTERIOR,
        CLEAN,
        DAMAGE_WEIGHTS_PATH,
        load_label_vectors,
    )

    with np.load(DAMAGE_WEIGHTS_PATH) as data:
        weights, bias = data["weights"], data["bias"]
    assert weights.shape == (2, 512) and bias.shape == (2,)

    analyzer = VisionAnalyzer.__new__(VisionAnalyzer)  # sin cargar el modelo de 91 MB
    analyzer._exterior = (list(_EXTERIOR), load_label_vectors()["exterior"])
    analyzer._damage = (weights, bias)
    scratches, crashes = weights / np.linalg.norm(weights, axis=1, keepdims=True)

    for direction in (scratches, crashes):  # basta con que lo vea uno de los dos
        analyzer._last_image = ("golpe.jpg", direction)
        damaged = analyzer.classify("golpe.jpg")
        assert damaged.label != CLEAN and damaged.label in _EXTERIOR
        assert damaged.probability > 0.5

    analyzer._last_image = ("sano.jpg", -scratches - crashes)
    clean = analyzer.classify("sano.jpg")
    assert clean.label == CLEAN
    assert clean.probability > 0.5
