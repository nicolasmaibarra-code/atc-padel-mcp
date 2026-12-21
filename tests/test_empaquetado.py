"""El notebook corre entero y la extensión .mcpb del repo tiene el mismo código que src/."""

import json
import sys
import types
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"


def _ejecutar_notebook(monkeypatch, tmp_path, **parametros):
    """Ejecuta todas las celdas con la API reemplazada por fixtures; devuelve (html mostrado, módulo)."""
    pytest.importorskip("pandas")
    monkeypatch.chdir(tmp_path)
    mostrado = []
    display = types.ModuleType("IPython.display")
    display.HTML, display.display = (lambda x: x), mostrado.append
    monkeypatch.setitem(sys.modules, "IPython", types.ModuleType("IPython"))
    monkeypatch.setitem(sys.modules, "IPython.display", display)
    mod = types.ModuleType("nb_atc")
    monkeypatch.setitem(sys.modules, "nb_atc", mod)
    busqueda = json.loads((FIX / "busqueda_moron_19.json").read_text(encoding="utf-8"))
    nb = json.loads((RAIZ / "notebooks" / "atc_padel_colab.ipynb").read_text(encoding="utf-8"))
    for celda in nb["cells"]:
        if celda["cell_type"] != "code":
            continue
        exec(compile("".join(celda["source"]), "celda", "exec"), mod.__dict__)  # noqa: S102
        if "FECHA" in mod.__dict__ and "ATCClient" not in mod.__dict__:
            mod.__dict__.update(parametros)
        elif "ATCClient" in mod.__dict__ and "resultado" not in mod.__dict__:
            mod.ATCClient.get = lambda self, path, params=None: busqueda
            mod.ahora = lambda: mod.datetime(2026, 12, 17, 12, 0, tzinfo=mod.TZ)
    return mostrado, mod


def test_notebook_muestra_la_tabla_y_exporta(monkeypatch, tmp_path):
    html, mod = _ejecutar_notebook(monkeypatch, tmp_path, FECHA="2026-12-18", HORA_DESDE="18", HORA_HASTA="20",
                                   DURACION_MIN="Cualquiera", EXPORTAR_CSV=True)
    assert len(mod.df) > 0 and len(html) == 1
    for col in ("Deporte", "Club", "Hora", "Precio", "Reservar"):
        assert col in html[0]
    assert list(tmp_path.glob("turnos_padel_gba_oeste_2026-12-18.csv"))


def test_notebook_parametro_invalido_sin_traceback(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="ya pasó"):
        _ejecutar_notebook(monkeypatch, tmp_path, FECHA="2026-12-01")


def test_extension_tiene_el_mismo_codigo_que_src():
    def norm(b: bytes) -> bytes:
        return b.replace(b"\r\n", b"\n")  # checkout de Windows

    with zipfile.ZipFile(RAIZ / "extension" / "atc-padel-mcp.mcpb") as z:
        en_zip = {n: norm(z.read(n)) for n in z.namelist() if n.endswith((".py", ".json", ".toml"))}
    en_repo = {p.relative_to(RAIZ).as_posix(): norm(p.read_bytes())
               for p in [*(RAIZ / "src").rglob("*.py"), RAIZ / "manifest.json", RAIZ / "pyproject.toml"]}
    distintos = [n for n in en_repo if en_zip.get(n) != en_repo[n]]
    assert not distintos, f"regenerá extension/atc-padel-mcp.mcpb (ver README): {distintos}"
