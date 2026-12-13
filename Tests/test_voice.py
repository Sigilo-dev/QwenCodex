from array import array

import pytest

from Voice import PauseDetector, arguments, clean_transcript


@pytest.mark.parametrize("spoken,expected", [
    ("Pon el botón a la izquierda, perdón, a la derecha.", "Pon el botón a la derecha."),
    ("Usa cinco, no, mejor seis", "Usa seis"),
    ("Ponlo rojo, no, azul.", "Ponlo azul."),
    ("Para el lunes, mejor dicho, el martes", "Para el martes"),
    ("Set it to red, sorry, blue.", "Set it to blue."),
    ("Abre el archivo, abre el archivo y edita", "Abre el archivo y edita"),
    ("Usa 6.2, quise decir 6.3", "Usa 6.3"),
])
def test_repairs(spoken, expected):
    assert clean_transcript(spoken) == expected


@pytest.mark.parametrize("phrase", [
    "No hagas commit ni push", "Es muy muy importante", "No, perdón, no lo envíes",
    "Usa /tmp/rojo, perdón, azul", "Repite abre el archivo abre el archivo",
    "Crea la carpeta, no, la borres", "La web, perdón, necesito ayuda",
    "Pon el logo, no, el icono", "No lo hagas no lo hagas",
])
def test_protected(phrase):
    assert clean_transcript(phrase) == phrase


def test_pause_requires_speech_and_resets():
    d = PauseDetector()
    voice = array("h", [1300]*800).tobytes()
    silence = bytes(1600)
    for _ in range(80):
        assert not d.feed(silence, 50000)
    for _ in range(8):
        assert not d.feed(voice, 50000)
    for _ in range(2):
        for _ in range(59):
            assert not d.feed(silence, 50000)
        assert not d.feed(voice, 50000)
    assert d.feed(silence, 3000000)


def test_language_and_cpu():
    for choice, expected in [("es", "es"), ("en", "en"), ("auto", "auto"), ("invalid", "es")]:
        args = arguments("out", choice)
        assert "-ng" in args and args[args.index("-l")+1] == expected
        assert ("--prompt" in args) == (expected != "auto")
