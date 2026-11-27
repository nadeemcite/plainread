import json

from plainread import prompts
from plainread.checkpoint import Checkpoint, atomic_write_text, chunk_cache_keys
from plainread.chunking import Chunk
from plainread.config import load_settings
from plainread.model import Block


def chunks(texts):
    return [
        Chunk(i, "c01", 1, "Ch", i, [Block(f"c01-b{i:04d}", "paragraph", t)])
        for i, t in enumerate(texts, 1)
    ]


def test_atomic_write(tmp_path):
    p = tmp_path / "a" / "b.json"
    atomic_write_text(p, "hello")
    assert p.read_text() == "hello"
    assert not (tmp_path / "a" / "b.json.tmp").exists()


def test_cache_keys_chain():
    s = load_settings(env={})
    pv = prompts.versions()
    k1 = chunk_cache_keys(chunks(["a", "b", "c"]), s, pv)
    k2 = chunk_cache_keys(chunks(["a", "B", "c"]), s, pv)
    assert k1[0] == k2[0] and k1[1] != k2[1] and k1[2] != k2[2]  # change flows forward
    k3 = chunk_cache_keys(chunks(["a", "b", "c"]), load_settings(env={}, level="A2"), pv)
    assert k3[0] != k1[0]
    k4 = chunk_cache_keys(chunks(["a", "b", "c"]), s, {**pv, "rewrite_system": 99})
    assert k4[0] != k1[0]


def test_settings_change_makes_new_folder(tmp_path):
    pv = prompts.versions()
    a = Checkpoint(tmp_path, "f" * 64, load_settings(env={}).settings_hash(pv))
    b = Checkpoint(tmp_path, "f" * 64, load_settings(env={}, level="A2").settings_hash(pv))
    assert a.dir != b.dir
    a.ensure()
    a.write_state({"x": 1})
    assert b.siblings() == [a.dir]


def test_load_chain_stops_at_bad_file(tmp_path):
    s = load_settings(env={})
    cs = chunks(["a", "b", "c"])
    keys = chunk_cache_keys(cs, s, prompts.versions())
    ck = Checkpoint(tmp_path, "e" * 64, "h" * 64)
    ck.ensure()
    for c, k in zip(cs, keys):
        ck.write_chunk(
            {
                "chunk_index": c.index,
                "cache_key": k,
                "block_ids": c.block_ids,
                "output": {},
                "memory_after": {},
            }
        )
    assert len(ck.load_chain(cs, keys)) == 3
    ck.chunk_path(2).write_text("{oops")
    assert len(ck.load_chain(cs, keys)) == 1
    rec = json.loads(ck.chunk_path(3).read_text())
    rec["cache_key"] = "different"
    ck.write_chunk({**rec, "chunk_index": 2, "cache_key": keys[1], "block_ids": cs[1].block_ids})
    ck.write_chunk(rec)
    assert len(ck.load_chain(cs, keys)) == 2


def test_state_has_no_secrets(tmp_path):
    s = load_settings(
        env={"PLAINREAD_API_KEY": "sk-secret-1", "PLAINREAD_BASE_URL": "http://priv.host/v1"}
    )
    ck = Checkpoint(tmp_path, "d" * 64, s.settings_hash())
    ck.write_state({"settings": s.public_dict()})
    t = ck.state_path.read_text()
    assert "sk-secret" not in t and "priv.host" not in t
