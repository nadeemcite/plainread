from plainread.memory import (
    Memory,
    Term,
    extract_json,
    glossary_lines,
    merge_update,
    overlap_tail,
    relevant_terms,
    shorten_story,
)


def mem():
    return Memory(
        "Scrooge is a mean old man.",
        "Stave 1, office, Scrooge",
        [
            Term(
                "Ebenezer Scrooge",
                "character",
                "Ebenezer Scrooge",
                ["Scrooge"],
                "Old businessman",
                1,
                1,
            ),
            Term("counting-house", "term", "office", [], "Use office", 1, 1),
            Term("Marley", "character", "Marley", [], "Dead partner", 1, 2),
        ],
    )


def test_merge_never_changes_render():
    m = merge_update(
        mem(),
        {
            "story_so_far": "More happened.",
            "now": "x",
            "new_terms": [
                {"source": "counting-house", "type": "term", "render": "shop"},
                {
                    "source": "Ebenezer Scrooge",
                    "type": "character",
                    "render": "Mr S",
                    "aliases": ["Mr. Scrooge"],
                },
                {"source": "Fred", "type": "character", "render": "Freddy", "note": "Nephew"},
                {"source": "", "type": "term", "render": "nothing"},
            ],
        },
        chunk_index=3,
    )
    by = {t.source: t for t in m.terms}
    assert by["counting-house"].render == "office"
    assert by["Ebenezer Scrooge"].render == "Ebenezer Scrooge"
    assert "Mr. Scrooge" in by["Ebenezer Scrooge"].aliases
    assert by["Fred"].render == "Fred"  # English mode: names never change
    assert "" not in by
    assert by["Fred"].first_seen_chunk == 3


def test_translation_render_chosen_once():
    m = merge_update(
        Memory(),
        {
            "story_so_far": "s",
            "new_terms": [{"source": "Fred", "type": "character", "render": "फ्रेड"}],
        },
        1,
        translating=True,
    )
    m2 = merge_update(
        m,
        {
            "story_so_far": "s",
            "new_terms": [{"source": "Fred", "type": "character", "render": "फ़्रेड"}],
        },
        2,
        translating=True,
    )
    assert m2.find("Fred").render == "फ्रेड"


def test_note_cap():
    long_note = " ".join(["word"] * 60)
    m = merge_update(
        mem(), {"story_so_far": "s", "updated_notes": [{"source": "Marley", "note": long_note}]}, 4
    )
    assert len(m.find("Marley").note.split()) <= 31


def test_relevant_terms():
    terms = relevant_terms(mem(), "Scrooge walked home.", recent=0)
    assert [t.source for t in terms] == ["Ebenezer Scrooge"]
    terms = relevant_terms(mem(), "Nothing here.", recent=10)
    assert terms[0].source == "Marley"  # most recently seen first


def test_glossary_budget_trims():
    m = mem()
    full = glossary_lines(m.terms, 1000)
    assert full.count("\n") == 2
    assert glossary_lines(m.terms, 20).count("\n") == 0
    assert 'keep as "Ebenezer Scrooge"' in full and 'use "office"' in full


def test_story_trim_keeps_latest():
    story = " ".join(f"Event number {i} happened in the town." for i in range(100))
    short = shorten_story(story, 60)
    assert "Event number 99" in short and "Event number 0 " not in short


def test_overlap_tail():
    assert overlap_tail(None) == "(none)"
    t = overlap_tail("One. Two is here. Three is there. Four is last.")
    assert t == "Two is here. Three is there. Four is last."


def test_extract_json():
    assert extract_json('Sure! {"a": {"b": 1}} trailing') == {"a": {"b": 1}}
    assert extract_json('```json\n{"x": "}"}\n```') == {"x": "}"}
    assert extract_json("no json") is None
