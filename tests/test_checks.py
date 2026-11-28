from plainread.checks import CheckContext, SourceBlock, language_ok, parse_tagged, run_checks
from plainread.llm import strip_think

A = "Scrooge sat alone in his cold office and counted his money very slowly, one coin at a time."
B = "Bob Cratchit worked in the small room next door, where the fire was tiny and the air was cold."
BLOCKS = [SourceBlock("c01-b0001", A), SourceBlock("c01-b0002", B)]


def ctx(**kw):
    base = dict(blocks=BLOCKS)
    base.update(kw)
    return CheckContext(**base)


def reply(a=A, b=B, extra=""):
    return f"{extra}[[c01-b0001]]\n{a}\n[[c01-b0002]]\n{b}"


def test_clean_pass():
    r = run_checks(reply(), ctx())
    assert r.passed, r.problems
    assert r.output == {"c01-b0001": A, "c01-b0002": B}


def test_missing_tag():
    r = run_checks(f"[[c01-b0001]]\n{A}", ctx())
    assert any("missing tags" in p for p in r.problems)


def test_unknown_and_order():
    r = run_checks(f"[[c01-b0002]]\n{B}\n[[c01-b0001]]\n{A}\n[[c09-b0001]]\nx", ctx())
    assert any("out of order" in p for p in r.problems)
    assert any("unknown tags" in p for p in r.problems)


def test_empty_block():
    r = run_checks(reply(b=""), ctx())
    assert any("empty" in p for p in r.problems)


def test_length_ratio():
    assert run_checks(reply(a="Short.", b="Tiny."), ctx()).problems
    long = A + " " + A + " " + A
    assert any("ratio" in p for p in run_checks(reply(a=long, b=long), ctx()).problems)


def test_overlap_strip_and_repair():
    tail = "The bell rang twelve times. Scrooge went to bed."
    r = run_checks(reply(a="Scrooge went to bed. " + A), ctx(overlap_tail=tail))
    assert r.passed and r.output["c01-b0001"] == A
    assert any("overlap" in s for s in r.stripped)
    tail3 = "One thing happened here. Two things happened then. Three things happened now."
    r = run_checks(reply(a=tail3 + " " + A), ctx(overlap_tail=tail3))
    assert any("repeated the previous" in p for p in r.problems)


def test_internal_dedupe():
    s = "The old man looked at the cold fire for a very long time."
    r = run_checks(reply(a=s + " " + s, b=B), ctx())
    assert any("repeated inside" in p for p in r.problems)
    blocks = [SourceBlock("c01-b0001", s + " " + s), SourceBlock("c01-b0002", B)]
    assert not any(
        "repeated inside" in p
        for p in run_checks(reply(a=s + " " + s), ctx(blocks=blocks)).problems
    )


def test_cross_chunk_dedupe_strips():
    prev = "Marley had been dead for seven long years on this very cold night in London."
    r = run_checks(reply(a=prev + " " + A), ctx(recent_outputs=[prev]))
    assert r.output["c01-b0001"] == A
    assert any("cross-chunk" in w for w in r.warnings)


def test_recap_phrase():
    r = run_checks(reply(a="As we saw, " + A), ctx())
    assert any("recap" in p for p in r.problems)
    blocks = [SourceBlock("c01-b0001", "As we saw, " + A), SourceBlock("c01-b0002", B)]
    assert run_checks(reply(a="As we saw, " + A), ctx(blocks=blocks)).passed


def test_meta_text():
    r = run_checks("Here is the rewritten text:\n" + reply(), ctx())
    assert r.passed and r.stripped
    r = run_checks(reply(a="Sure, here it is.\n" + A), ctx())
    assert r.passed and r.output["c01-b0001"] == A
    r = run_checks(reply(a="Note: I simplified this."), ctx())
    assert any("meta" in p for p in r.problems)


def test_think_stripped():
    assert strip_think("<think>hmm</think>\nhello") == "hello"
    r = run_checks("<think>plan the answer</think>\n" + reply(), ctx())
    assert r.passed and "think" not in r.output["c01-b0001"]


def test_names_kept():
    names = [("Scrooge", ["Scrooge", "Ebenezer"]), ("Cratchit", ["Cratchit", "Bob"])]
    assert run_checks(reply(), ctx(names=names)).passed
    r = run_checks(reply(a=A.replace("Scrooge", "The old man")), ctx(names=names))
    assert any('"Scrooge"' in p for p in r.problems)


def test_numbers_warning():
    blocks = [
        SourceBlock("c01-b0001", "In 1843 he had 12 coins and a long cold winter ahead of him.")
    ]
    r = run_checks(
        "[[c01-b0001]]\nIn that year he had some coins and a long cold winter ahead.",
        ctx(blocks=blocks),
    )
    assert r.passed and any("1843" in w for w in r.warnings)


def test_new_entities():
    r = run_checks(reply(a=A + " He met Robert and Alice and Henry and Mabel there."), ctx())
    assert any("new names" in w for w in r.warnings)
    assert r.review
    assert not run_checks(reply(), ctx()).review


def test_sentence_start_inside_quotes_is_not_a_new_name():
    # Seen in a real Alice run: “Maybe it is…” was reported as a new name.
    out = (
        A
        + " She said, “Maybe it is late.” He said, “Listen to me!” — Someone laughed. Was it you?' Maybe not."
    )
    r = run_checks(reply(a=out), ctx())
    assert not any("new names" in w for w in r.warnings)


def test_language_check():
    assert language_ok("यह एक सरल वाक्य है।", "hi")
    assert not language_ok("This is plain English text.", "hi")
    assert language_ok("El hombre viejo estaba solo en su oficina fría.", "es")
    assert not language_ok("The old man was alone and he said that it was cold.", "es")
    r = run_checks(reply(), ctx(translating=True, lang="hi", ratio_chunk=(0.4, 2.5)))
    assert any("target language" in p for p in r.problems)


def test_parse_tagged_multiline():
    pairs, pre = parse_tagged("ok\n[[a]]\nline one\nline two\n[[b]] inline text")
    assert pairs == [("a", "line one\nline two"), ("b", "inline text")]
    assert pre == "ok"
