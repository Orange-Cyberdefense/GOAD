"""Task 2c: strict map schema, per-user JSON pass, dst safety, UTF-16, markdown."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import gen_rename_md as g  # noqa: E402
import rename_lab as rl  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "rename-map.example.json"
TEXT = {".json", ".txt", ".ps1", ""}
MAP = [("north.sevenkingdoms.local", "emea.apextask.net"), ("north", "emea")]

CONFIG = {
    "lab": {
        "domains": {
            "corp.local": {
                "users": {
                    "alice.doe": {"firstname": "Alice", "surname": "Doe", "description": "Alice Doe",
                                  "sAMAccountName": "alice.doe", "path": "CN=Users,DC=corp,DC=local"},
                    "bob.doe": {"firstname": "Bob", "surname": "Doe", "description": "Bob Doe (admin)",
                                "username": "bob.doe"},
                    "carol.doee": {"firstname": "Carol", "surname": "Doee", "description": "Carol Doee",
                                   "display_name": "Carol Doee", "city": "Oldtown"},
                }
            }
        }
    }
}


def write_map(tmp_path, obj):
    p = tmp_path / "m.json"
    p.write_text(json.dumps(obj))
    return p


def run_cli(tmp_path, src, extra=(), dst_name="out"):
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"other": [{"old": "north", "new": "emea"}]}))
    dst = tmp_path / dst_name
    return dst, subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "rename_lab.py"),
         "--map", str(mp), "--src", str(src), "--dst", str(dst), *extra],
        capture_output=True, text=True)


# ---- schema ---------------------------------------------------------------
def test_load_fixture_pairs():
    pairs = dict(rl.load_map(FIXTURE))
    assert pairs["corp.local"] == "example.net"
    assert pairs["alice.doe"] == "anna.keller"
    assert pairs["doe_svc"] == "app_svc"
    assert pairs["Sw0rdfish"] == "Passw0rd1"
    assert "sql_svc" not in pairs  # decision keep -> no pair
    assert "Doe" not in pairs and "Alice" not in pairs  # names are per-user, not global


def test_load_map_rejects_unknown_top_level(tmp_path):
    with pytest.raises(ValueError, match="unknown top-level"):
        rl.load_map(write_map(tmp_path, {"bogus": []}))


def test_load_map_rejects_unknown_field(tmp_path):
    with pytest.raises(ValueError, match="unknown field"):
        rl.load_map(write_map(tmp_path, {"hosts": [{"old": "a", "new": "b", "extra": "x"}]}))
    with pytest.raises(ValueError, match="unknown field"):
        rl.load_map(write_map(tmp_path, {"hosts": [{"old": "a", "new": "b", "new_given": "x"}]}))


def test_load_map_rejects_duplicate_old(tmp_path):
    with pytest.raises(ValueError, match="duplicate"):
        rl.load_map(write_map(tmp_path, {
            "hosts": [{"old": "a", "new": "b"}],
            "other": [{"old": "a", "new": "b"}],
        }))


def test_load_map_rejects_bad_shapes(tmp_path):
    for bad in (
        {"hosts": {"a": "b"}},
        {"hosts": [{"old": "a"}]},
        {"service_accounts": [{"old": "a", "new": "b", "decision": "maybe"}]},
        {"service_accounts": [{"old": "a", "new": "b"}]},
        {"allow_leftovers": [1]},
        {"users": [{"old": "a", "new": "b"}]},
    ):
        with pytest.raises(ValueError):
            rl.load_map(write_map(tmp_path, bad))


def test_service_account_keep_needs_no_new(tmp_path):
    assert rl.load_map(write_map(tmp_path, {"service_accounts": [{"old": "x_svc", "decision": "keep"}]})) == []


def test_load_full_users_and_allow():
    full = rl.load_map_full(FIXTURE)
    assert [u["old"] for u in full["users"]] == ["alice.doe", "bob.doe", "carol.doee"]
    assert "docs/*" in full["allow_leftovers"]


def test_misspelled_host_other_entry_applied():
    m = rl.load_map(FIXTURE)
    assert rl.apply_map("ping fileserver and fileservr", m) == "ping filesrv01 and filesrv1o"


# ---- JSON user pass ---------------------------------------------------------
def test_rewrite_user_records_per_user():
    users = rl.load_map_full(FIXTURE)["users"]
    out = rl.rewrite_user_records(json.loads(json.dumps(CONFIG)), users)
    u = out["lab"]["domains"]["corp.local"]["users"]
    assert list(u) == ["anna.keller", "ben.weber", "clara.fischer"]  # order kept
    assert (u["anna.keller"]["firstname"], u["anna.keller"]["surname"]) == ("Anna", "Keller")
    assert (u["ben.weber"]["firstname"], u["ben.weber"]["surname"]) == ("Ben", "Weber")
    assert (u["clara.fischer"]["firstname"], u["clara.fischer"]["surname"]) == ("Clara", "Fischer")
    assert u["anna.keller"]["description"] == "Anna Keller"
    assert u["ben.weber"]["description"] == "Ben Weber (admin)"
    assert u["clara.fischer"]["display_name"] == "Clara Fischer"
    assert u["anna.keller"]["sAMAccountName"] == "anna.keller"
    assert u["ben.weber"]["username"] == "ben.weber"
    assert u["clara.fischer"]["city"] == "Oldtown"  # cities are left to the global map


def test_rename_tree_applies_user_pass_to_lab_config(tmp_path):
    src = tmp_path / "src"
    (src / "data").mkdir(parents=True)
    (src / "data" / "config.json").write_text(json.dumps(CONFIG, indent=4), encoding="utf-8")
    full = rl.load_map_full(FIXTURE)
    rep = rl.rename_tree(src, tmp_path / "dst", rl.load_map(FIXTURE), TEXT, users=full["users"])
    assert rep.errors == []
    out = (tmp_path / "dst" / "data" / "config.json").read_text()
    assert out.startswith('{\n    "lab"')  # indentation preserved
    cfg = json.loads(out)
    u = cfg["lab"]["domains"]["example.net"]["users"]
    assert {x["surname"] for x in u.values()} == {"Keller", "Weber", "Fischer"}
    assert u["clara.fischer"]["city"] == "Berlin"


def test_user_pass_only_for_data_config(tmp_path):
    src = tmp_path / "src"
    (src / "other").mkdir(parents=True)
    (src / "other" / "config.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    full = rl.load_map_full(FIXTURE)
    rl.rename_tree(src, tmp_path / "dst", [], TEXT, users=full["users"])
    cfg = json.loads((tmp_path / "dst" / "other" / "config.json").read_text())
    assert "alice.doe" in cfg["lab"]["domains"]["corp.local"]["users"]


def test_cli_user_config_flag(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "lab.json").write_text(json.dumps(CONFIG))
    dst = tmp_path / "out"
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "rename_lab.py"), "--map", str(FIXTURE),
         "--src", str(src), "--dst", str(dst), "--user-config", "lab.json"],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "clara.fischer" in (dst / "lab.json").read_text()


# ---- dst safety -------------------------------------------------------------
def test_rename_tree_does_not_wipe_existing_dst(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("north")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "keep.txt").write_text("precious")
    rl.rename_tree(src, dst, MAP, TEXT)
    assert (dst / "keep.txt").read_text() == "precious"
    assert (dst / "a.txt").read_text() == "emea"


def test_cli_refuses_nonempty_dst_without_force(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_text("north")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "keep.txt").write_text("x")
    dst, r = run_cli(tmp_path, src)
    assert r.returncode != 0
    assert "--force" in r.stdout + r.stderr
    assert not (dst / "a.txt").exists()
    dst, r = run_cli(tmp_path, src, ["--force"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert (dst / "keep.txt").read_text() == "x"
    assert (dst / "a.txt").read_text() == "emea"


def test_cli_allows_empty_existing_dst(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_text("north")
    (tmp_path / "out").mkdir()
    dst, r = run_cli(tmp_path, src)
    assert r.returncode == 0, r.stdout + r.stderr


# ---- UTF-16 -----------------------------------------------------------------
@pytest.mark.parametrize("enc,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")])
def test_utf16_rewritten_with_same_bom(tmp_path, enc, bom):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.ps1").write_bytes(bom + "Join north.sevenkingdoms.local\r\n".encode(enc))
    rep = rl.rename_tree(src, tmp_path / "dst", MAP, TEXT)
    assert rep.binary_files == []
    assert Path("a.ps1") in rep.changed_files
    assert (tmp_path / "dst" / "a.ps1").read_bytes() == bom + "Join emea.apextask.net\r\n".encode(enc)


def test_utf16_scanned_for_leftovers(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"\xff\xfe" + "north\n".encode("utf-16-le"))
    hits = rl.scan_leftovers(tmp_path, ["north"], [])
    assert [(h.path.name, h.line_no) for h in hits] == [("a.txt", 1)]


# ---- markdown ---------------------------------------------------------------
def test_gen_rename_md_fixture():
    md = g.render(json.loads(FIXTURE.read_text()))
    assert "## Domains" in md and "| `corp.local` | `example.net` |" in md
    assert "## Users" in md and "| `alice.doe` | `anna.keller` |" in md
    assert "Alice Doe" in md and "Anna Keller" in md
    assert "## Service accounts" in md and "| `sql_svc` | keep |" in md
    assert "| `Sw0rdfish` | `Passw0rd1` | themed password |" in md
    assert "| `fileservr` | `filesrv1o` |" in md
    assert "## Allowed leftovers" in md and "`docs/*`" in md
    assert md.count("| Old | New") >= 9


def test_gen_rename_md_cli(tmp_path):
    out = tmp_path / "RENAME-MAP.md"
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "gen_rename_md.py"), "--map", str(FIXTURE), "--out", str(out)],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.read_text(encoding="utf-8").startswith("# ")


def _user(old, given, sn, new_given, new_sn, new):
    return {"old": old, "old_given": given, "old_surname": sn,
            "new_given": new_given, "new_surname": new_sn, "new": new}


def test_user_sam_rule_enforced(tmp_path):
    ok = _user("a.b", "A", "B", "Anna", "Keller", "anna.keller")
    rl.load_map(write_map(tmp_path, {"users": [ok]}))
    bad = _user("a.b", "A", "B", "Anna", "Keller", "annak")
    with pytest.raises(ValueError, match="first.last"):
        rl.load_map(write_map(tmp_path, {"users": [bad]}))


def test_duplicate_new_sam_rejected(tmp_path):
    u = [_user("a.b", "A", "B", "Anna", "Keller", "anna.keller"),
         _user("c.d", "C", "D", "Anna", "Keller", "anna.keller")]
    with pytest.raises(ValueError, match="duplicate new"):
        rl.load_map(write_map(tmp_path, {"users": u}))


def test_duplicate_new_within_section_rejected(tmp_path):
    with pytest.raises(ValueError, match="duplicate new"):
        rl.load_map(write_map(tmp_path, {"hosts": [{"old": "a", "new": "x"}, {"old": "b", "new": "x"}]}))


def test_cli_dst_is_file(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (tmp_path / "out").write_text("i am a file")
    dst, r = run_cli(tmp_path, src)
    assert r.returncode == 2
    assert "not a directory" in r.stdout
