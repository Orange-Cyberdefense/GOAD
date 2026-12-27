"""Task 4: engine fixes found while generating ad/APEXTASK.

- per-user pass: descriptions/display names that are just the person's name are
  rewritten case-insensitively and even when they carry a misspelled given name
  or surname (GOAD: "Viserys Targaryen" with surname "targaryen",
  "Darnerys Targaryen", "Robert Lanister" on robert.baratheon, "missandei").
- scan-only CLI mode with a list of files whose content could not be inspected
  as text, and binaries also searched as UTF-16LE.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rename_lab as rl  # noqa: E402


def _u(old, og, osn, ng, nsn):
    return {"old": old, "old_given": og, "old_surname": osn, "new_given": ng,
            "new_surname": nsn, "new": f"{ng.lower()}.{nsn.lower()}"}


USERS = [
    _u("viserys.targaryen", "viserys", "targaryen", "Victor", "Laurent"),
    _u("daenerys.targaryen", "daenerys", "targaryen", "Diana", "Moreau"),
    _u("robert.baratheon", "Robert", "Baratheon", "Robert", "Mitchell"),
    _u("missandei", "missandei", "-", "Mia", "Andersson"),
    _u("samwell.tarly", "Samwell", "Tarly", "Samuel", "Bauer"),
    _u("hodor", "hodor", "hodor", "Hugo", "Meyer"),
]


def _rewrite(users_cfg):
    cfg = {"lab": {"domains": {"d": {"users": users_cfg}}}}
    return rl.rewrite_user_records(cfg, USERS)["lab"]["domains"]["d"]["users"]


def test_description_case_insensitive_full_name():
    u = _rewrite({"viserys.targaryen": {"firstname": "viserys", "surname": "targaryen",
                                        "description": "Viserys Targaryen"}})
    assert u["victor.laurent"]["description"] == "Victor Laurent"


def test_description_with_misspelled_given_name():
    u = _rewrite({"daenerys.targaryen": {"firstname": "daenerys", "surname": "targaryen",
                                         "description": "Darnerys Targaryen"}})
    assert u["diana.moreau"]["description"] == "Diana Moreau"


def test_description_with_misspelled_surname():
    u = _rewrite({"robert.baratheon": {"firstname": "Robert", "surname": "Baratheon",
                                       "description": "Robert Lanister"}})
    assert u["robert.mitchell"]["description"] == "Robert Mitchell"


def test_description_single_name():
    u = _rewrite({"missandei": {"firstname": "missandei", "surname": "-", "description": "missandei"}})
    assert u["mia.andersson"]["description"] == "Mia Andersson"


def test_description_free_text_kept():
    u = _rewrite({
        "samwell.tarly": {"firstname": "Samwell", "surname": "Tarly",
                          "description": "Samwell Tarly (Password : Heartsbane)"},
        "hodor": {"firstname": "hodor", "surname": "hodor", "description": "Brainless Giant"},
    })
    assert u["samuel.bauer"]["description"] == "Samuel Bauer (Password : Heartsbane)"
    assert u["hugo.meyer"]["description"] == "Brainless Giant"


def test_uninspected_files_lists_binaries(tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    (tmp_path / "b.dll").write_bytes(b"MZ\x00\x01\x02")
    assert [p.as_posix() for p in rl.uninspected_files(tmp_path)] == ["b.dll"]


def test_binary_scanned_as_utf16(tmp_path):
    (tmp_path / "b.dll").write_bytes(b"MZ\x00\x00" + "x north y".encode("utf-16-le"))
    hits = rl.scan_leftovers(tmp_path, ["north"], [])
    assert [(h.path.name, h.line_no) for h in hits] == [("b.dll", 0)]


def _scan_cli(tmp_path, root, extra=()):
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"other": [{"old": "north", "new": "emea"}],
                              "allow_leftovers": ["ok/*"]}))
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "rename_lab.py"),
                           "--map", str(mp), "--scan", str(root), *extra],
                          capture_output=True, text=True)


def test_cli_scan_only(tmp_path):
    root = tmp_path / "lab"
    (root / "ok").mkdir(parents=True)
    (root / "a.txt").write_text("emea")
    (root / "ok" / "b.txt").write_text("north")  # allowed by allow_leftovers
    (root / "c.bin").write_bytes(b"\x00\x01")
    r = _scan_cli(tmp_path, root)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "c.bin" in r.stdout and "not inspected" in r.stdout.lower()
    assert r.stdout.strip().endswith("OK")
    (root / "d.txt").write_text("north")
    r = _scan_cli(tmp_path, root)
    assert r.returncode == 1
    assert "LEFTOVER d.txt:1" in r.stdout


def test_cli_scan_rejects_src_dst(tmp_path):
    r = _scan_cli(tmp_path, tmp_path, ["--src", str(tmp_path)])
    assert r.returncode == 2
