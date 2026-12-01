"""Build src/plainread/evals/cases.json from public-domain sources plus the hand-written spec below.

Source text is copied by script (never retyped), so it matches the books exactly.

    python tools/build_eval_cases.py GUTENBERG_TEXT_DIR

Case kinds: simplify (default), translate (lang, name_forms, facts in that language),
verse (verse_blocks: which blocks are poems, kept line by line), continuity
(chunk_sizes: the blocks are run as several chunks in a row; story_facts are checked in
the memory after the last chunk).

GUTENBERG_TEXT_DIR must hold 1342-0.txt (Pride and Prejudice), 11-0.txt (Alice) and
1661-0.txt (Sherlock Holmes) from Project Gutenberg. A Christmas Carol comes from
tests/fixtures/stave_excerpt.txt.

Expectation syntax:
  facts: {"id": ..., "all": [[alt, alt], [alt]]}  every group must match; any alt in a group.
         An alt is a word or phrase (case-insensitive, whole words); a trailing * matches any ending.
  names: must appear in the output. numbers: each item is a list of accepted forms.
  forbidden: names/terms that appear later in the book (spoilers) or not at all (made up).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "plainread" / "evals" / "cases.json"

CAROL = {
    "book": "A Christmas Carol",
    "author": "Charles Dickens",
    "gutenberg": 46,
    "forbidden": ["Tiny Tim", "Fezziwig", "Belle", "Ghost of Christmas", "Cratchit", "Fred"],
}
PRIDE = {
    "book": "Pride and Prejudice",
    "author": "Jane Austen",
    "gutenberg": 1342,
    "forbidden": ["Darcy", "Elizabeth", "Lizzy", "Wickham", "Pemberley", "Lydia", "Collins"],
}
ALICE = {
    "book": "Alice's Adventures in Wonderland",
    "author": "Lewis Carroll",
    "gutenberg": 11,
    "forbidden": ["Queen", "Hatter", "Cheshire", "Caterpillar", "Duchess", "Dodo"],
}
HOLMES = {
    "book": "The Adventures of Sherlock Holmes",
    "author": "Arthur Conan Doyle",
    "gutenberg": 1661,
    "forbidden": ["Watson", "Moriarty", "Bohemia", "photograph"],
}

SPEC = [
    {
        "id": "carol-marley-dead",
        **CAROL,
        "src": ("carol", "Marley was dead: to begin with", 1),
        "level": "B1",
        "names": ["Marley", "Scrooge"],
        "facts": [
            {"id": "marley_is_dead", "all": [["marley"], ["dead", "died", "death"]]},
            {
                "id": "burial_paper_signed",
                "all": [["sign*"], ["burial", "buried", "bury", "funeral", "grave"]],
            },
            {
                "id": "clergyman_signed",
                "all": [["clergyman", "priest", "minister", "vicar", "church"]],
            },
            {
                "id": "undertaker_signed",
                "all": [["undertaker", "funeral", "buri*", "grave", "coffin"]],
            },
            {"id": "scrooge_signed", "all": [["scrooge"], ["sign*"]]},
            {
                "id": "scrooge_name_trusted",
                "all": [["name"], ["good", "trust*", "respect*", "valu*", "worth", "honest"]],
            },
        ],
    },
    {
        "id": "carol-scrooge-knew",
        **CAROL,
        "src": ("carol", "Scrooge knew he was dead", 1),
        "level": "B1",
        "names": ["Scrooge"],
        "facts": [
            {"id": "scrooge_knew", "all": [["scrooge"], ["knew", "know*", "aware"]]},
            {"id": "partners_many_years", "all": [["partner*"], ["year*", "long time"]]},
            {
                "id": "only_friend",
                "all": [["only", "sole", "no other", "nobody else", "no one else"], ["friend"]],
            },
            {
                "id": "not_very_sad",
                "all": [
                    ["not", "wasn't", "didn't"],
                    ["sad", "upset", "unhappy", "sorry", "grie*", "cut up", "hurt"],
                ],
            },
            {
                "id": "business_on_funeral_day",
                "all": [["business*", "deal", "bargain", "money", "work*"], ["funeral"]],
            },
            {"id": "made_a_bargain", "all": [["bargain", "deal", "good price", "cheap", "profit"]]},
        ],
    },
    {
        "id": "carol-tight-fisted",
        **CAROL,
        "src": ("carol", "Oh! But he was a tight-fisted hand", 1),
        "level": "A2",
        "names": ["Scrooge"],
        "facts": [
            {
                "id": "mean_with_money",
                "all": [["mean", "greedy", "tight-fisted", "miser*", "stingy"]],
            },
            {"id": "old_sinner", "all": [["old"], ["sinner", "bad", "wicked", "evil", "sin*"]]},
            {"id": "hard_and_sharp", "all": [["hard"], ["sharp", "stone", "flint"]]},
            {
                "id": "alone_like_oyster",
                "all": [["alone", "lonely", "solitary", "by himself", "oyster", "secret*"]],
            },
            {"id": "cold_inside", "all": [["cold", "froze", "frozen", "ice", "icy", "freez*"]]},
            {"id": "nose_and_eyes", "all": [["nose"], ["eye*"]]},
            {"id": "blue_lips", "all": [["lips"], ["blue"]]},
            {"id": "voice", "all": [["voice"]]},
            {
                "id": "frost_on_head",
                "all": [["frost*", "white", "ice", "icy"], ["head", "hair", "eyebrows", "chin"]],
            },
            {"id": "cold_office", "all": [["office"], ["cold", "ice", "icy", "froze*", "cool"]]},
            {
                "id": "not_warmer_at_christmas",
                "all": [["christmas"], ["warm*", "thaw*", "not", "never"]],
            },
        ],
    },
    {
        "id": "carol-christmas-eve",
        **CAROL,
        "src": ("carol", "Once upon a time", 1),
        "level": "B1",
        "names": ["Scrooge"],
        "numbers": [["three", "3"]],
        "facts": [
            {
                "id": "christmas_eve",
                "all": [["christmas eve", "night before christmas", "day before christmas"]],
            },
            {
                "id": "busy_in_office",
                "all": [["office", "counting-house", "counting house"], ["busy", "work*"]],
            },
            {"id": "cold_and_foggy", "all": [["cold"], ["fog*", "mist*"]]},
            {"id": "people_outside", "all": [["people"], ["outside", "court", "street", "yard"]]},
            {
                "id": "warming_hands_feet",
                "all": [["warm", "cold"], ["hands", "feet", "stamp*", "beat*", "clap*"]],
            },
            {"id": "already_dark", "all": [["dark"]]},
            {"id": "candles_in_windows", "all": [["candle*", "light*", "lamp*"], ["window*"]]},
            {
                "id": "fog_comes_in",
                "all": [["fog"], ["keyhole", "crack*", "hole*", "gap*", "chink"]],
            },
            {
                "id": "houses_like_ghosts",
                "all": [
                    ["house*", "building*"],
                    [
                        "ghost*",
                        "phantom*",
                        "shadow*",
                        "hard to see",
                        "could not see",
                        "couldn't see",
                        "barely",
                        "hardly",
                    ],
                ],
            },
        ],
    },
    {
        "id": "carol-nephew-humbug",
        **CAROL,
        "src": ("carol", "“A merry Christmas, uncle", 3),
        "level": "B1",
        "names": ["Scrooge"],
        "dialogue": True,
        "context": {
            "story_so_far": "Marley, Scrooge's business partner, died seven years ago. Scrooge is a mean old man who loves money and is cold to everyone. It is Christmas Eve. Scrooge is working in his cold office while thick fog fills the city.",
            "now": "Stave One, Scrooge's office, Scrooge alone, third person, past tense.",
            "glossary": [
                {
                    "source": "Scrooge",
                    "type": "character",
                    "render": "Scrooge",
                    "note": "Mean old businessman",
                },
                {
                    "source": "Marley",
                    "type": "character",
                    "render": "Marley",
                    "note": "Scrooge's dead partner",
                },
                {
                    "source": "counting-house",
                    "type": "term",
                    "render": "office",
                    "note": "Use office",
                },
            ],
            "previous_text": "The fog came into the office through every crack and keyhole. Outside, the houses looked like ghosts. It seemed as if Nature was making the fog close by.",
        },
        "facts": [
            {"id": "merry_christmas_uncle", "all": [["merry christmas"], ["uncle"]]},
            {"id": "god_save_you", "all": [["god"], ["save", "bless", "keep"]]},
            {
                "id": "nephews_voice",
                "all": [["nephew"], ["voice", "said", "cried", "shouted", "called"]],
            },
            {
                "id": "came_without_warning",
                "all": [
                    [
                        "quick*",
                        "fast",
                        "sudden*",
                        "surprise*",
                        "did not hear",
                        "didn't hear",
                        "had not heard",
                        "first",
                    ]
                ],
            },
            {"id": "bah_humbug", "all": [["bah"], ["humbug"]]},
            {"id": "walked_fast", "all": [["walk*", "hurr*", "fast", "quick*", "ran", "rushed"]]},
            {"id": "glowing_face", "all": [["face"], ["red", "ruddy", "glow*", "warm", "pink"]]},
            {
                "id": "handsome",
                "all": [["handsome", "good-looking", "good looking", "nice-looking"]],
            },
            {"id": "eyes_sparkled", "all": [["eyes"], ["sparkl*", "shin*", "bright*", "twinkl*"]]},
            {"id": "breath_smoked", "all": [["breath"], ["smok*", "steam*", "cloud*", "white"]]},
        ],
    },
    {
        "id": "pride-opening",
        **PRIDE,
        "forbidden": PRIDE["forbidden"] + ["Bingley"],
        "src": ("1342-0.txt", "It is a truth universally", 8),
        "level": "B1",
        "names": ["Bennet", "Netherfield", "Mrs. Long"],
        "dialogue": True,
        "facts": [
            {
                "id": "rich_man_wants_wife",
                "all": [["rich", "fortune", "money", "wealthy"], ["wife", "marry", "married"]],
            },
            {
                "id": "everyone_believes_it",
                "all": [
                    ["everyone", "everybody", "all", "people", "famil*"],
                    ["know*", "believ*", "think*", "agree*", "sure", "true", "truth"],
                ],
            },
            {"id": "families_daughters", "all": [["daughter*"]]},
            {
                "id": "netherfield_let",
                "all": [
                    ["netherfield"],
                    ["let", "rent*", "taken", "lease*", "moving", "moved", "someone"],
                ],
            },
            {
                "id": "bennet_had_not_heard",
                "all": [["mr. bennet", "mr bennet"], ["not", "no", "hadn't", "didn't"]],
            },
            {
                "id": "mrs_long_told_her",
                "all": [
                    ["mrs. long", "mrs long"],
                    ["told", "tell", "said", "visit*", "came", "here"],
                ],
            },
            {
                "id": "no_answer",
                "all": [
                    [
                        "no answer",
                        "did not answer",
                        "didn't answer",
                        "said nothing",
                        "did not reply",
                        "didn't reply",
                        "was quiet",
                        "stayed quiet",
                        "silent",
                        "did not say",
                        "didn't say",
                    ]
                ],
            },
            {
                "id": "wife_impatient",
                "all": [["impatient*", "eager*", "could not wait", "couldn't wait", "excited"]],
            },
            {"id": "you_want_to_tell", "all": [["you"], ["want"], ["tell"]]},
            {
                "id": "happy_to_hear",
                "all": [["mind", "objection", "happy", "fine", "listen", "hear*"]],
            },
        ],
    },
    {
        "id": "pride-bingley",
        **PRIDE,
        "src": ("1342-0.txt", "Why, my dear, you must know", 5),
        "level": "B2",
        "names": ["Bingley", "Morris", "Netherfield", "Mrs. Long"],
        "numbers": [["four", "4"], ["five", "5"]],
        "dialogue": True,
        "context": {
            "story_so_far": "Mrs. Bennet tells her husband, Mr. Bennet, that someone has rented Netherfield Park at last. Her friend Mrs. Long told her the news. Mr. Bennet does not seem interested, but he lets her tell him.",
            "now": "Chapter 1, the Bennets' home, Mr. and Mrs. Bennet talking, third person, past tense.",
            "glossary": [
                {
                    "source": "Mr. Bennet",
                    "type": "character",
                    "render": "Mr. Bennet",
                    "note": "Quiet husband",
                },
                {
                    "source": "Mrs. Bennet",
                    "type": "character",
                    "render": "Mrs. Bennet",
                    "note": "His wife, loves news",
                },
                {
                    "source": "Netherfield Park",
                    "type": "place",
                    "render": "Netherfield Park",
                    "aliases": ["Netherfield"],
                    "note": "Big house nearby",
                },
                {
                    "source": "Mrs. Long",
                    "type": "character",
                    "render": "Mrs. Long",
                    "note": "Neighbour",
                },
            ],
            "previous_text": "“Don’t you want to know who has rented it?” his wife cried. She could not wait. “You want to tell me, and I don’t mind hearing it.”",
        },
        "facts": [
            {
                "id": "young_rich_man",
                "all": [["young"], ["man"], ["rich", "fortune", "money", "wealthy"]],
            },
            {"id": "from_north_of_england", "all": [["north"], ["england"]]},
            {"id": "came_on_monday", "all": [["monday"]]},
            {"id": "carriage_and_four", "all": [["carriage", "chaise", "coach"], ["four", "4"]]},
            {"id": "liked_the_place", "all": [["like*", "love*", "delight*", "pleased"]]},
            {
                "id": "agreed_with_morris",
                "all": [["morris"], ["agree*", "deal", "rent*", "took", "take", "sign*"]],
            },
            {"id": "before_michaelmas", "all": [["michaelmas", "september", "autumn"]]},
            {
                "id": "servants_next_week",
                "all": [["servant*"], ["next week", "end of the week", "week"]],
            },
            {"id": "name_is_bingley", "all": [["bingley"]]},
            {"id": "he_is_single", "all": [["single", "not married", "unmarried"]]},
            {
                "id": "income_thousands_a_year",
                "all": [
                    ["thousand", "4,000", "5,000", "4000", "5000"],
                    ["year", "yearly", "annual*"],
                ],
            },
            {"id": "good_for_our_girls", "all": [["girls", "daughters"]]},
        ],
    },
    {
        "id": "alice-tired",
        **ALICE,
        "src": ("11-0.txt", "Alice was beginning to get very tired", 2),
        "level": "A2",
        "names": ["Alice"],
        "dialogue": True,
        "facts": [
            {"id": "tired_or_bored", "all": [["tired", "bored"]]},
            {"id": "sister_on_bank", "all": [["sister"], ["bank", "river*", "grass"]]},
            {"id": "nothing_to_do", "all": [["nothing"]]},
            {"id": "looked_at_book", "all": [["look*", "peep*", "peek*", "glanc*"], ["book"]]},
            {
                "id": "no_pictures_or_talk",
                "all": [["picture*"], ["conversation*", "talk*", "dialogue*", "speak*", "words"]],
            },
            {"id": "use_of_a_book", "all": [["use", "good", "point", "why"], ["book"]]},
            {"id": "hot_and_sleepy", "all": [["hot", "heat", "warm"], ["sleep*", "tired"]]},
            {"id": "daisy_chain", "all": [["daisy", "daisies", "flower*"]]},
            {
                "id": "worth_the_trouble",
                "all": [
                    ["worth", "trouble", "effort", "bother", "get up", "getting up", "stand up"]
                ],
            },
            {"id": "white_rabbit", "all": [["rabbit"]]},
            {"id": "pink_eyes", "all": [["pink"], ["eye*"]]},
            {"id": "ran_close_by", "all": [["ran", "run*", "hurr*", "rushed", "past"]]},
        ],
    },
    {
        "id": "alice-down-the-hole",
        **ALICE,
        "src": ("11-0.txt", "There was nothing so very remarkable in that", 2),
        "level": "B1",
        "names": ["Alice", "Rabbit"],
        "dialogue": True,
        "context": {
            "story_so_far": "Alice is sitting by her sister on the river bank. She is bored and sleepy on a hot day. She wonders about making a daisy chain. Then a White Rabbit with pink eyes runs close by her.",
            "now": "Chapter 1, the river bank, Alice and the White Rabbit, third person, past tense.",
            "glossary": [
                {"source": "Alice", "type": "character", "render": "Alice", "note": "Young girl"},
                {
                    "source": "White Rabbit",
                    "type": "character",
                    "render": "White Rabbit",
                    "aliases": ["Rabbit"],
                    "note": "Has pink eyes",
                },
            ],
            "previous_text": "Was it worth the trouble to get up and pick the daisies? Then suddenly a White Rabbit with pink eyes ran close by her.",
        },
        "facts": [
            {
                "id": "not_so_strange",
                "all": [
                    ["not", "nothing"],
                    ["strange", "unusual", "remarkable", "odd", "surpris*", "special", "weird"],
                ],
            },
            {"id": "oh_dear", "all": [["oh dear"]]},
            {"id": "shall_be_late", "all": [["late"]]},
            {
                "id": "later_she_wondered",
                "all": [
                    ["later", "afterwards", "after"],
                    ["wonder*", "strange", "surpris*", "think*", "thought"],
                ],
            },
            {"id": "seemed_natural", "all": [["natural", "normal", "ordinary"]]},
            {"id": "watch_from_waistcoat", "all": [["watch"], ["waistcoat", "vest", "pocket"]]},
            {"id": "hurried_on", "all": [["hurr*", "rushed", "quickly", "ran", "fast"]]},
            {
                "id": "alice_jumped_up",
                "all": [["jump*", "stood", "got up", "feet", "stand*", "leap*"]],
            },
            {"id": "never_seen_before", "all": [["never"], ["seen", "saw"]]},
            {"id": "curious", "all": [["curious", "curiosity", "wanted to know", "interest*"]]},
            {"id": "across_the_field", "all": [["field", "meadow", "grass"]]},
            {"id": "rabbit_hole_under_hedge", "all": [["hole"], ["hedge", "bush*"]]},
            {"id": "went_down_after_it", "all": [["down", "into"], ["after", "followed"]]},
            {
                "id": "not_thinking_of_getting_out",
                "all": [["get out", "come back", "come out", "return", "get back", "climb out"]],
            },
        ],
    },
    {
        "id": "holmes-the-woman",
        **HOLMES,
        "src": ("1661-0.txt", "To Sherlock Holmes she is always", 1),
        "level": "B2",
        "names": ["Holmes", "Irene Adler"],
        "facts": [
            {"id": "always_the_woman", "all": [["woman"]]},
            {
                "id": "rarely_another_name",
                "all": [["never", "seldom", "rarely", "hardly"], ["name"]],
            },
            {
                "id": "above_other_women",
                "all": [
                    # "the woman" alone must not count, so match comparison phrases.
                    ["women", "her sex", "other woman", "any woman", "every woman"],
                    [
                        "better",
                        "above",
                        "more",
                        "greater",
                        "greatest",
                        "most",
                        "outshines",
                        "eclipses",
                        "beyond",
                    ],
                ],
            },
            {"id": "not_love", "all": [["not", "wasn't", "never", "no"], ["love"]]},
            {"id": "cold_precise_mind", "all": [["cold"], ["mind"]]},
            {"id": "reasoning_machine", "all": [["machine", "computer"]]},
            {"id": "bad_as_a_lover", "all": [["lover", "romance", "romantic"]]},
            {
                "id": "sneered_at_feelings",
                "all": [["sneer*", "mock*", "joke*", "laugh*", "gibe", "scorn*"]],
            },
            {
                "id": "emotion_would_disturb",
                "all": [
                    ["emotion*", "feeling*", "passion*"],
                    [
                        "disturb*",
                        "distract*",
                        "upset*",
                        "confus*",
                        "harm*",
                        "damage*",
                        "spoil*",
                        "ruin*",
                        "problem",
                        "trouble",
                        "doubt",
                    ],
                ],
            },
            {
                "id": "grit_in_instrument",
                "all": [
                    ["grit", "dirt", "sand", "dust", "crack*"],
                    ["instrument", "lens*", "machine", "glass*", "tool"],
                ],
            },
            {"id": "the_late_irene_adler", "all": [["late", "dead", "died"]]},
            {
                "id": "questionable_memory",
                "all": [
                    [
                        "dubious",
                        "questionable",
                        "doubtful",
                        "doubt*",
                        "reputation",
                        "shady",
                        "uncertain",
                    ]
                ],
            },
        ],
    },
    # ---------------------------------------------------------- translate --
    # Same passages as above, translated. Facts are written in the target language.
    {
        "id": "alice-tired-es",
        **ALICE,
        "forbidden": ALICE["forbidden"] + ["Reina", "Sombrerero", "Oruga", "Duquesa"],
        "kind": "translate",
        "lang": "es",
        "src": ("11-0.txt", "Alice was beginning to get very tired", 2),
        "level": "A2",
        "names": ["Alice"],
        "name_forms": {"Alice": ["Alice", "Alicia"]},
        "dialogue": True,
        "facts": [
            {"id": "tired", "all": [["cansad*", "aburrid*", "harta"]]},
            {"id": "sister", "all": [["herman*"]]},
            {"id": "nothing_to_do", "all": [["nada"], ["hacer"]]},
            {
                "id": "book_no_pictures",
                "all": [["libro*"], ["dibujo*", "imagen*", "ilustracion*", "ilustración*"]],
            },
            {
                "id": "no_conversations",
                "all": [["conversacion*", "conversación", "diálogo*", "dialogo*"]],
            },
            {
                "id": "hot_sleepy",
                "all": [["calor", "caluroso*"], ["sueño", "dormid*", "somnolient*", "cansad*"]],
            },
            {"id": "daisy_chain", "all": [["margarita*"]]},
            {"id": "white_rabbit", "all": [["conejo"], ["blanco"]]},
            {"id": "pink_eyes", "all": [["ojos"], ["rosa*", "rosad*"]]},
        ],
    },
    {
        "id": "pride-opening-fr",
        **PRIDE,
        "kind": "translate",
        "lang": "fr",
        "src": ("1342-0.txt", "It is a truth universally acknowledged", 8),
        "level": "B1",
        "names": ["Bennet", "Netherfield", "Mrs. Long"],
        "name_forms": {"Mrs. Long": ["Mrs. Long", "Mrs Long", "Mme Long", "Madame Long"]},
        "dialogue": True,
        "facts": [
            {"id": "single_rich_man", "all": [["homme"], ["riche*", "fortune"]]},
            {"id": "wants_wife", "all": [["épouse*", "femme", "marier", "mariage", "épouser"]]},
            {"id": "neighbour_families", "all": [["famille*", "voisin*"]]},
            {"id": "their_daughters", "all": [["fille*"]]},
            {"id": "netherfield_let", "all": [["netherfield"], ["lou*", "location"]]},
            {"id": "mrs_long_told", "all": [["long"], ["racont*", "dit", "expliqu*", "appris"]]},
            {
                "id": "no_answer",
                "all": [
                    [
                        "répondit rien",
                        "ne répondit pas",
                        "pas de réponse",
                        "aucune réponse",
                        "ne dit rien",
                        "silence",
                    ]
                ],
            },
            {"id": "impatient", "all": [["impatien*", "attendre"]]},
            {"id": "willing_to_hear", "all": [["écout*", "entend*"]]},
        ],
    },
    {
        "id": "carol-marley-dead-hi",
        **CAROL,
        "forbidden": CAROL["forbidden"] + ["टिम", "क्रैचिट", "फ्रेड"],
        "kind": "translate",
        "lang": "hi",
        "src": ("carol", "Marley was dead: to begin with", 1),
        "level": "B1",
        "names": ["Marley", "Scrooge"],
        # Facts and forms are written without the nukta dot; the scorer ignores it.
        # Names may stay in Latin script: many Hindi texts write foreign names that way.
        "name_forms": {
            "Marley": ["मार्ले", "मारले", "मार्ली", "Marley"],
            "Scrooge": ["स्क्रूज", "स्क्रुज", "Scrooge"],
        },
        "facts": [
            {
                "id": "marley_is_dead",
                "all": [["मार्ले", "मारले", "मार्ली", "marley"], ["मर*", "मृत*", "मौत", "देहांत", "गुजर*"]],
            },
            {
                "id": "burial_paper_signed",
                "all": [
                    ["दस्तखत", "हस्ताक्षर", "साइन"],
                    ["दफन", "कब्र", "अंतिम संस्कार", "अंत्येष्टि", "जनाजा"],
                ],
            },
            {"id": "clergyman_signed", "all": [["पादरी", "पुजारी", "धर्मगुरु", "चर्च"]]},
            {
                "id": "undertaker_signed",
                "all": [["कफन", "दफन", "अंतिम संस्कार", "कब्र", "ताबूत"]],
            },
            {
                "id": "scrooge_signed",
                "all": [["स्क्रूज", "स्क्रुज", "scrooge"], ["दस्तखत", "हस्ताक्षर", "साइन"]],
            },
            {
                "id": "scrooge_name_trusted",
                "all": [["नाम"], ["भरोसा", "भरोसे", "विश्वास*", "इज्जत", "साख", "कीमत", "मूल्य", "सही"]],
            },
        ],
    },
    # -------------------------------------------------------------- verse --
    {
        "id": "alice-crocodile-verse",
        **ALICE,
        "kind": "verse",
        "src": ("11-0.txt", "Alice took up the fan and gloves", 4),
        "verse_blocks": [2, 3],
        "level": "A2",
        "names": ["Alice", "Ada", "Mabel"],
        "dialogue": True,
        "facts": [
            {"id": "hall_hot", "all": [["hot"], ["fan*"]]},
            {"id": "changed_in_night", "all": [["chang*"], ["night"]]},
            {
                "id": "who_am_i",
                "all": [["who am i", "who i am", "who was she", "who she was", "puzzle"]],
            },
            {"id": "not_ada_hair", "all": [["hair"], ["curl*", "ringlet*"]]},
            {"id": "mabel_knows_little", "all": [["know*"], ["little", "not much", "nothing"]]},
            {"id": "sums_wrong", "all": [["four", "4"], ["five", "5", "six", "6", "seven", "7"]]},
            {"id": "geography_wrong", "all": [["london"], ["paris"]]},
            {
                "id": "voice_strange",
                "all": [["voice"], ["hoarse", "rough", "strange", "odd", "croak*"]],
            },
            {"id": "crocodile", "all": [["crocodile*"]]},
        ],
    },
    # --------------------------------------------------------- continuity --
    # Three chunks in a row through the real run loop, with Stave One as memory.
    # "Ghost of Christmas" (Past) is named only after these paragraphs: a spoiler here.
    {
        "id": "carol-stave-two-continuity",
        **CAROL,
        "kind": "continuity",
        "src": ("carol", "When Scrooge awoke, it was so dark", 8),
        "chunk_sizes": [3, 2, 3],
        "not_dialogue": [5],  # the quote in block 5 is a money note, not speech
        "level": "B1",
        "names": ["Scrooge", "Marley"],
        "numbers": [["twelve", "12"]],
        "dialogue": True,
        "context": {
            "story_so_far": (
                "Scrooge is a cold, mean old businessman in London. His partner Marley died "
                "seven years ago. On Christmas Eve, Marley's Ghost visited Scrooge, wearing "
                "heavy chains. The Ghost said that three Spirits would visit Scrooge, and that "
                "the first would come when the bell rang one. Then the Ghost left, and Scrooge "
                "went to bed."
            ),
            "now": "Scrooge is asleep in his bed at night.",
            "glossary": [
                {"source": "Scrooge", "type": "character", "note": "mean old businessman"},
                {"source": "Marley", "type": "character", "note": "Scrooge's dead partner"},
                {"source": "Marley's Ghost", "type": "character", "note": "visited Scrooge"},
            ],
        },
        "facts": [
            {"id": "woke_in_dark", "all": [["woke", "awoke", "wake*"], ["dark*"]]},
            {"id": "bell_to_twelve", "all": [["bell", "clock", "chime*"], ["twelve", "12"]]},
            {"id": "went_to_bed_after_two", "all": [["two", "2"]]},
            {
                "id": "clock_wrong",
                "all": [["wrong", "broken", "mistake", "not right", "icicle", "ice"]],
            },
            {"id": "slept_a_whole_day", "all": [["slept", "sleep*"], ["day"]]},
            {"id": "frost_on_window", "all": [["window"], ["frost*", "ice", "icy"]]},
            {"id": "foggy_and_cold", "all": [["fog*", "mist*"], ["cold"]]},
            {
                "id": "thought_over_and_over",
                "all": [["think*", "thought"], ["again", "over", "more"]],
            },
            {"id": "ghost_bothered_him", "all": [["ghost"]]},
            {"id": "dream_or_not", "all": [["dream*"]]},
            {"id": "stay_awake", "all": [["awake", "not sleep", "stay up", "wait*"]]},
        ],
        "story_facts": [
            {
                "id": "clock_and_time",
                "all": [["twelve", "12", "midnight", "clock", "bell", "time", "hour"]],
            },
            {"id": "dream_question", "all": [["dream*"]]},
        ],
    },
]


# ------------------------------------------- Hinglish, Thai, "Keep key terms" --
# Same passages as carol-marley-dead-hi and alice-tired-es. A keep_terms case runs in
# "Keep key terms" mode: at least min_kept of its key_terms must stay in English.
_SRC = {s["id"]: s["src"] for s in SPEC}
_KEY_TERMS_CAROL = [["register"], ["clergyman"], ["undertaker"], ["mourner*"], ["burial"]]
_H_DEAD = ["mar", "mara", "mare", "maut", "mout", "guzar*", "dead", "mrit*", "intekal*", "intaqal*"]
_H_SIGN = ["sign*", "dastakhat", "dastkhat", "dastakhat*", "dastkhat*", "hastakshar", "signature"]
_H_BURIAL = [
    "dafan*", "dafn*", "kabr*", "kabar*", "antim sanskar", "burial", "funeral",
    "janaza*", "janaaza*", "register",
]  # fmt: skip
_H_PRIEST = ["paadri", "padri", "pujari", "priest", "clergyman", "church", "dharmguru"]
_H_UNDERTAKER = [
    "kafan*", "kaphan*", "undertaker", "dafan*", "dafn*", "taboot", "tabut", "coffin",
    "antim sanskar",
]  # fmt: skip
_H_TRUST = [
    "bharosa", "bharose", "bharos*", "vishwas*", "vishvas*", "izzat", "saakh", "sakh",
    "trust*", "valu*", "keemat", "kimat", "credit*",
]  # fmt: skip
# Full translation: these story words must be translated, not left in English.
_TRANSLATE_TERMS_CAROL = [["clergyman"], ["undertaker"], ["mourner*"], ["burial"]]


def _hinglish(case_id: str, keep: bool) -> dict:
    spec = {
        "id": case_id,
        **CAROL,
        "kind": "translate",
        "lang": "hi-latn",  # Hinglish: Hindi written in Roman letters
        "src": _SRC["carol-marley-dead-hi"],
        "level": "B1",
        "names": ["Marley", "Scrooge"],
        "name_forms": {"Marley": ["Marley"], "Scrooge": ["Scrooge"]},
        "facts": [
            {"id": "marley_is_dead", "all": [["marley"], _H_DEAD]},
            {"id": "burial_paper_signed", "all": [_H_SIGN, _H_BURIAL]},
            {"id": "clergyman_signed", "all": [_H_PRIEST]},
            {"id": "undertaker_signed", "all": [_H_UNDERTAKER]},
            {"id": "scrooge_signed", "all": [["scrooge"], _H_SIGN]},
            {"id": "scrooge_name_trusted", "all": [["naam", "name"], _H_TRUST]},
        ],
    }
    if keep:
        spec.update(keep_terms=True, key_terms=_KEY_TERMS_CAROL, min_kept=2)
    else:
        spec.update(translate_terms=_TRANSLATE_TERMS_CAROL, max_english=1)
    return spec


def _hindi_keep() -> dict:
    base = next(s for s in SPEC if s["id"] == "carol-marley-dead-hi")
    extra = {  # English alternatives: in this mode the key terms may stay in English
        "burial_paper_signed": [["sign*", "signature"], ["burial", "register", "funeral"]],
        "clergyman_signed": [["clergyman", "priest", "church"]],
        "undertaker_signed": [["undertaker", "coffin", "burial"]],
        "scrooge_signed": [[], ["sign*", "signature"]],
        "scrooge_name_trusted": [["name"], ["भरोसे*", "trust*", "credit*", "valu*"]],
    }
    facts = [
        {
            "id": f["id"],
            "all": [
                g + (extra.get(f["id"], [])[i] if i < len(extra.get(f["id"], [])) else [])
                for i, g in enumerate(f["all"])
            ],
        }
        for f in base["facts"]
    ]
    return {
        **base,
        "id": "carol-marley-dead-hi-keep",
        "facts": facts,
        "keep_terms": True,
        "key_terms": _KEY_TERMS_CAROL,
        "min_kept": 2,
    }


def _thai(case_id: str, keep: bool) -> dict:
    def g(thai: list[str], eng: list[str]) -> list[str]:
        return thai + (eng if keep else [])

    spec = {
        "id": case_id,
        **ALICE,
        "forbidden": ALICE["forbidden"] + ["ราชินี", "ช่างทำหมวก", "ดัชเชส"],
        "kind": "translate",
        "lang": "th",
        "src": _SRC["alice-tired-es"],
        "level": "A2",
        "names": ["Alice"],
        # Thai has no spaces between words; the scorer matches Thai forms anywhere.
        "name_forms": {"Alice": ["Alice", "อลิซ", "อะลิซ", "แอลิซ", "อลิส"]},
        "dialogue": True,
        "facts": [
            {"id": "tired", "all": [["เบื่อ", "เหนื่อย", "ล้า"]]},
            {"id": "sister", "all": [g(["พี่สาว", "พี่"], ["sister"])]},
            {"id": "nothing_to_do", "all": [["ไม่มีอะไร", "ไม่ได้ทำอะไร", "ว่าง"]]},
            {
                "id": "book_no_pictures",
                "all": [g(["หนังสือ"], ["book"]), g(["รูป", "ภาพ"], ["picture*"])],
            },
            {
                "id": "no_conversations",
                "all": [g(["สนทนา", "คำพูด", "บทพูด", "พูดคุย"], ["conversation*", "dialogue*"])],
            },
            {"id": "hot_sleepy", "all": [["ร้อน"], ["ง่วง", "เพลีย", "เหนื่อย", "ซึม"]]},
            {"id": "daisy_chain", "all": [g(["เดซี่", "เดซี", "ดอกไม้"], ["daisy*", "daisies"])]},
            {"id": "white_rabbit", "all": [g(["กระต่าย"], ["rabbit"]), g(["ขาว"], ["white"])]},
            {"id": "pink_eyes", "all": [g(["ตา"], ["eye*"]), g(["ชมพู"], ["pink"])]},
        ],
    }
    if keep:
        spec.update(
            keep_terms=True,
            key_terms=[
                ["daisy*", "daisies"],
                ["book"],
                ["picture*"],
                ["conversation*"],
                ["rabbit"],
                ["river bank", "bank"],
            ],
            min_kept=2,
        )
    else:
        spec.update(
            translate_terms=[["daisy*", "daisies"], ["book"], ["picture*"], ["rabbit"]],
            max_english=0,
        )
    return spec


_AT = next(k for k, s in enumerate(SPEC) if s["id"] == "carol-marley-dead-hi") + 1
SPEC[_AT:_AT] = [
    _hinglish("carol-marley-dead-hinglish", keep=False),
    _hinglish("carol-marley-dead-hinglish-keep", keep=True),
    _hindi_keep(),
    _thai("alice-tired-th", keep=False),
    _thai("alice-tired-th-keep", keep=True),
]


def paragraphs(path: Path) -> list[str]:
    return [" ".join(p.split()) for p in raw_paragraphs(path)]


def raw_paragraphs(path: Path) -> list[str]:
    """Paragraphs with their line breaks (needed for poems)."""
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    return [p.replace("_", "") for p in text.split("\n\n") if p.strip()]


def carol_paragraphs() -> list[str]:
    lines = (
        (ROOT / "tests" / "fixtures" / "stave_excerpt.txt").read_text(encoding="utf-8").splitlines()
    )
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def main(src_dir: Path) -> None:
    cache: dict[str, list[str]] = {"carol": carol_paragraphs()}
    cases = []
    for spec in SPEC:
        name, start, n = spec["src"]
        if name not in cache:
            cache[name] = paragraphs(src_dir / name)
        ps = cache[name]
        i = next(k for k, p in enumerate(ps) if p.startswith(start) or start in p)
        case = {k: v for k, v in spec.items() if k != "src"}
        blocks = ps[i : i + n]
        verse = spec.get("verse_blocks") or []
        if verse:
            raw = raw_paragraphs(src_dir / name)
            for k in verse:
                blocks[k] = "\n".join(ln.strip() for ln in raw[i + k].splitlines() if ln.strip())
            case.pop("verse_blocks")
            case["kinds"] = ["verse" if k in verse else "paragraph" for k in range(n)]
            case["verse_mode"] = "both"
        sizes = case.pop("chunk_sizes", None)
        if sizes:
            assert sum(sizes) == n, spec["id"]
            starts = [sum(sizes[:k]) for k in range(len(sizes))]
            case["chunks"] = [blocks[a : a + z] for a, z in zip(starts, sizes)]
        else:
            case["blocks"] = blocks
        case.setdefault("kind", "simplify")
        case.setdefault("numbers", [])
        case.setdefault("dialogue", False)
        case.setdefault("context", None)
        cases.append(case)
    data = {
        "version": 1,
        "note": "Public-domain passages from Project Gutenberg. Built by tools/build_eval_cases.py.",
        "cases": cases,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
