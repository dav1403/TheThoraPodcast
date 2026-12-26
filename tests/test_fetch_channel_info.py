"""fetch_channel_info: targeted rewrite of one channel's descriptions."""
import importlib
import json
import sys
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


@pytest.fixture
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("YOUTUBE_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=lambda **k: None))
    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace())
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("fetch_channel_info", None)
    m = importlib.import_module("fetch_channel_info")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "feeds").mkdir()
    chans = [{"slug": s, "enabled": True, "youtube_channel_id": s, "podcast_author": s,
              "podcast_language": "fr"} for s in ("a", "b", "c")]
    Path("channels.json").write_text(json.dumps(chans), encoding="utf-8")
    for s in ("a", "b"):
        Path(f"feeds/{s}.channel_info.json").write_text(
            json.dumps({"page_description": "old", "seo_description": "old"}), encoding="utf-8")
    monkeypatch.setattr(m, "fetch_youtube_info", lambda i: {"title": i, "description": ""})
    monkeypatch.setattr(m, "generate_descriptions",
                        lambda *a: {"seo_description": "new", "page_description": "new"})
    yield m
    sys.modules.pop("fetch_channel_info", None)


def page(slug):
    f = Path(f"feeds/{slug}.channel_info.json")
    return json.loads(f.read_text(encoding="utf-8"))["page_description"] if f.exists() else None


def test_default_only_fills_missing(mod, monkeypatch):
    monkeypatch.delenv("REGENERATE_SLUGS", raising=False)
    mod.main()
    assert (page("a"), page("b"), page("c")) == ("old", "old", "new")


def test_regenerate_touches_only_the_requested_slug(mod, monkeypatch):
    monkeypatch.setenv("REGENERATE_SLUGS", " a ")
    mod.main()
    assert (page("a"), page("b"), page("c")) == ("new", "old", None)


def test_failed_regeneration_keeps_the_old_text(mod, monkeypatch):
    def boom(*a):
        raise RuntimeError("refusal")
    monkeypatch.setenv("REGENERATE_SLUGS", "a")
    monkeypatch.setattr(mod, "generate_descriptions", boom)
    with pytest.raises(SystemExit):
        mod.main()
    assert page("a") == "old"


def test_unknown_slug_is_an_error(mod, monkeypatch):
    monkeypatch.setenv("REGENERATE_SLUGS", "nope")
    with pytest.raises(SystemExit):
        mod.main()
