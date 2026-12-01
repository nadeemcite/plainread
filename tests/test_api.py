"""plainread.api: the library entry points used by the web worker."""

from __future__ import annotations

import zipfile

import pytest

from plainread.api import ConfigError, clean_book, convert_book, make_settings
from plainread.checks import hinglish_ok, language_ok
from plainread.rewrite import system_prompt

from .conftest import FIX
from .fakes import FakeLLM

CAROL = FIX / "christmas_carol.epub"


def _epub_text(path) -> str:
    with zipfile.ZipFile(path) as z:
        return "".join(
            z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xhtml")
        )


def test_clean_book_writes_an_epub_without_a_model(tmp_path):
    r = clean_book(CAROL, tmp_path, env={})
    assert r.epub.suffix == ".epub" and r.epub.exists()
    assert r.chunks == 0
    assert "Marley" in _epub_text(r.epub)


def test_convert_book_with_a_fake_model(tmp_path):
    r = convert_book(CAROL, tmp_path / "out", level="A2", env={}, llm=FakeLLM())
    assert r.epub.exists()
    assert r.chunks > 0 and r.passed == r.chunks and r.needs_review == 0
    assert [f.suffix for f in r.files].count(".epub") == 1  # epub only, no markdown


def test_convert_book_calls_progress_for_every_chunk(tmp_path):
    seen = []
    r = convert_book(
        CAROL, tmp_path, env={}, llm=FakeLLM(), progress=lambda c, rec, total: seen.append(total)
    )
    assert len(seen) == r.chunks


def test_settings_come_only_from_env_argument(monkeypatch):
    monkeypatch.setenv("PLAINREAD_MODEL", "from-os-environ")
    assert make_settings({}).model == "gemma4:31b"
    assert make_settings({"PLAINREAD_MODEL": "m"}).model == "m"


def test_hinglish_alias_and_keep_terms_reach_the_prompt():
    s = make_settings({}, lang="Hinglish", keep_terms=True)
    assert s.lang == "hi-latn" and s.translating
    p = system_prompt(s, has_verse=False)
    assert "Roman" in p and "never Devanagari" in p
    assert "Keep key terms in English" in p
    plain = system_prompt(make_settings({}, lang="th"), has_verse=False)
    assert "Keep key terms" not in plain and "Hinglish" not in plain


def test_keep_terms_needs_a_translation():
    with pytest.raises(ConfigError):
        make_settings({}, keep_terms=True)


def test_keep_terms_changes_the_settings_hash_only_when_on():
    base = make_settings({}, lang="th")
    assert base.settings_hash() == make_settings({}, lang="th", keep_terms=False).settings_hash()
    assert base.settings_hash() != make_settings({}, lang="th", keep_terms=True).settings_hash()


def test_hinglish_language_check():
    assert hinglish_ok("Marley mar chuka tha. Is baat mein koi shak nahi hai.")
    assert language_ok(
        "Scrooge ne register par sign kiya, aur uska naam bahut bharosemand tha.", "hi-latn"
    )
    assert not hinglish_ok("Marley was dead. There is no doubt about that.")
    assert not hinglish_ok("मार्ले मर चुका था। इसमें कोई शक नहीं है।")
