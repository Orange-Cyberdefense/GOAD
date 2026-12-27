import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rename_lab as rl  # noqa: E402

MAP = [
    ("sevenkingdoms.local", "apextask.net"),
    ("north.sevenkingdoms.local", "emea.apextask.net"),
    ("sevenkingdoms", "apextask"),
    ("north", "emea"),
    ("jon.snow", "marco.rossi"),
    ("hodor", "hugo.meyer"),
    ("Stark", "Keller"),
    ("StarkWallpaper", "KellerWallpaper"),
    ("kingslanding", "apextask-dc1"),
]
TEXT = {".json", ".txt", ".ps1", ".yml", ""}


def test_longest_first():
    assert rl.apply_map("north.sevenkingdoms.local", MAP) == "emea.apextask.net"
    assert rl.apply_map("sevenkingdoms.local", MAP) == "apextask.net"
    # order of the mapping list must not matter
    assert rl.apply_map("north.sevenkingdoms.local", list(reversed(MAP))) == "emea.apextask.net"


def test_fqdn_host_and_domain():
    assert rl.apply_map("kingslanding.sevenkingdoms.local", MAP) == "apextask-dc1.apextask.net"


def test_netbios_case():
    assert rl.apply_map(r"NORTH\jon.snow", MAP) == r"EMEA\marco.rossi"
    assert rl.apply_map(r'"NORTH\\jon.snow"', MAP) == r'"EMEA\\marco.rossi"'
    assert rl.apply_map(r"north\jon.snow SEVENKINGDOMS\x", MAP) == r"emea\marco.rossi APEXTASK\x"
    assert rl.apply_map("Sevenkingdoms North", MAP) == "Apextask Emea"


def test_json_escaped_key_with_backslash():
    m = [("NORTH\\jon.snow", "EMEA\\marco.rossi")]
    assert rl.apply_map(r"NORTH\jon.snow", m) == r"EMEA\marco.rossi"
    assert rl.apply_map(r"NORTH\\jon.snow", m) == r"EMEA\\marco.rossi"
    assert rl.apply_map(r"NORTH\\\\jon.snow", m) == r"EMEA\\\\marco.rossi"


def test_dn_form():
    assert (
        rl.apply_map("DC=north,DC=sevenkingdoms,DC=local", MAP)
        == "DC=emea,DC=apextask,DC=net"
    )
    assert (
        rl.apply_map("OU=Vale,DC=sevenkingdoms,DC=local", MAP)
        == "OU=Vale,DC=apextask,DC=net"
    )
    assert rl.apply_map("dc=north,dc=sevenkingdoms,dc=local", MAP) == "dc=emea,dc=apextask,dc=net"


def test_substring_safety():
    assert rl.apply_map("northern lights, north", MAP) == "northern lights, emea"
    assert rl.apply_map("Starks and Stark", MAP) == "Starks and Keller"
    assert rl.apply_map("xhodor hodors hodor", MAP) == "xhodor hodors hugo.meyer"


def test_whole_token_listed_substring_replaceable():
    assert rl.apply_map("StarkWallpaper.jpg", MAP) == "KellerWallpaper.jpg"
    assert rl.apply_map("Stark.jpg", MAP) == "Keller.jpg"


def test_password_with_digit_token():
    m = [("Ess0s", "Newpw"), ("Ess", "X")]
    assert rl.apply_map("pw=Ess0s!", m) == "pw=Newpw!"
    assert rl.apply_map("Ess0sX", m) == "Ess0sX"


def test_conflicting_duplicate_keys():
    with pytest.raises(ValueError):
        rl.apply_map("a", [("north", "x"), ("north", "y")])


def make_tree(base: Path) -> Path:
    src = base / "src"
    (src / "scripts" / "north").mkdir(parents=True)
    (src / "data").mkdir()
    (src / "scripts" / "north" / "jon.snow.ps1").write_bytes(
        b"Add-User north.sevenkingdoms.local\r\n"
    )
    (src / "data" / "config.json").write_text(
        json.dumps({"domain": "sevenkingdoms.local", "u": "NORTH\\jon.snow"}), encoding="utf-8"
    )
    (src / "data" / "inventory").write_text("[default]\nkingslanding\n", encoding="utf-8")
    (src / "data" / "blob.bin").write_bytes(b"\x00\x01sevenkingdoms\x00")
    (src / "data" / "notes.md").write_text("sevenkingdoms notes", encoding="utf-8")
    return src


def snapshot(root: Path):
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def test_file_and_dir_names_renamed(tmp_path):
    src = make_tree(tmp_path)
    dst = tmp_path / "dst"
    rep = rl.rename_tree(src, dst, MAP, TEXT)
    assert (dst / "scripts" / "emea" / "marco.rossi.ps1").is_file()
    assert not (dst / "scripts" / "north").exists()
    body = (dst / "scripts" / "emea" / "marco.rossi.ps1").read_bytes()
    assert body == b"Add-User emea.apextask.net\r\n"  # CRLF preserved
    cfg = json.loads((dst / "data" / "config.json").read_text())
    assert cfg == {"domain": "apextask.net", "u": "EMEA\\marco.rossi"}
    assert (dst / "data" / "inventory").read_text() == "[default]\napextask-dc1\n"
    assert (src / "scripts" / "north").exists()  # source untouched
    assert rep.errors == []


def test_binary_reported(tmp_path):
    src = make_tree(tmp_path)
    dst = tmp_path / "dst"
    rep = rl.rename_tree(src, dst, MAP, TEXT)
    assert Path("data/blob.bin") in [Path(p) for p in rep.binary_files]
    assert (dst / "data" / "blob.bin").read_bytes() == b"\x00\x01sevenkingdoms\x00"
    # text-like file with an extension not in text_exts is reported, not silently skipped
    assert Path("data/notes.md") in [Path(p) for p in rep.unprocessed_files]


def test_binary_name_still_renamed(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "north.bin").write_bytes(b"\x00\xff")
    rep = rl.rename_tree(src, tmp_path / "dst", MAP, TEXT)
    assert (tmp_path / "dst" / "emea.bin").exists()
    assert rep.binary_files


def test_idempotent(tmp_path):
    src = make_tree(tmp_path)
    d1, d2 = tmp_path / "d1", tmp_path / "d2"
    rl.rename_tree(src, d1, MAP, TEXT)
    rl.rename_tree(d1, d2, MAP, TEXT)
    assert snapshot(d1) == snapshot(d2)


def test_name_collision_reported(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "north.txt").write_text("a")
    (src / "emea.txt").write_text("b")
    rep = rl.rename_tree(src, tmp_path / "dst", MAP, TEXT)
    assert rep.errors


def test_leftover_scan_flags_old_name(tmp_path):
    src = make_tree(tmp_path)
    hits = rl.scan_leftovers(src, ["sevenkingdoms", "north"], [])
    assert any("jon.snow.ps1" in str(h.path) and h.line_no == 1 for h in hits)
    assert any(h.line_no == 0 for h in hits)  # path-name hit
    assert any(Path(h.path).name == "blob.bin" for h in hits)  # binary scanned
    dst = tmp_path / "dst"
    rl.rename_tree(src, dst, MAP, TEXT)
    hits = rl.scan_leftovers(dst, ["sevenkingdoms", "north"], [])
    # only the binary and the unprocessed (non-text-ext) file keep old names
    assert {Path(h.path).name for h in hits} == {"blob.bin", "notes.md"}


def test_leftover_scan_substring_and_case(tmp_path):
    (tmp_path / "a.txt").write_text("northern\nNORTH\\x\nnorth.local\n")
    hits = rl.scan_leftovers(tmp_path, ["north"], [])
    assert sorted(h.line_no for h in hits if h.line_no) == [2, 3]


def test_leftover_allow_list(tmp_path):
    (tmp_path / "a.txt").write_text("north here\nkeep north-of-wall\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "b.txt").write_text("north\n")
    hits = rl.scan_leftovers(tmp_path, ["north"], ["keep north-of-wall", "docs/*"])
    assert [(Path(h.path).name, h.line_no) for h in hits] == [("a.txt", 1)]


def test_validate_json(tmp_path):
    (tmp_path / "ok.json").write_text("{}")
    (tmp_path / "bad.json").write_text("{")
    errs = rl.validate_json(tmp_path)
    assert len(errs) == 1 and "bad.json" in str(errs[0])


def run_cli(tmp_path, src, extra=()):
    mp = tmp_path / "map.json"
    def ents(pairs):
        return [{"old": o, "new": n} for o, n in pairs]

    mp.write_text(
        json.dumps(
            {
                "domains": ents(MAP[:2]),
                "other": ents([
                    ("north", "emea"),
                    ("kingslanding", "apextask-dc1"),
                    ("jon.snow", "marco.rossi"),
                    ("sevenkingdoms", "apextask"),
                ]),
            }
        )
    )
    dst = tmp_path / "out"
    return dst, subprocess.run(
        [
            sys.executable, str(ROOT / "scripts" / "rename_lab.py"),
            "--map", str(mp), "--src", str(src), "--dst", str(dst), *extra,
        ],
        capture_output=True, text=True,
    )


def test_cli_ok(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.json").write_text('{"d": "north.sevenkingdoms.local"}')
    dst, r = run_cli(tmp_path, src)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((dst / "a.json").read_text()) == {"d": "emea.apextask.net"}


def test_cli_leftover_hit_nonzero(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.txt").write_text("hello kingslanding")
    (src / "b.bin").write_bytes(b"\x00north\x00")
    dst, r = run_cli(tmp_path, src)
    assert r.returncode != 0
    assert "b.bin" in r.stdout + r.stderr


def test_cli_allow_file(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "b.bin").write_bytes(b"\x00north\x00")
    allow = tmp_path / "allow.txt"
    allow.write_text("# comment\nb.bin\n")
    dst, r = run_cli(tmp_path, src, ["--allow-file", str(allow)])
    assert r.returncode == 0, r.stdout + r.stderr


def test_cli_invalid_json_nonzero(tmp_path):
    src = tmp_path / "s"
    src.mkdir()
    (src / "a.json").write_text('{"d": north.sevenkingdoms.local}')
    dst, r = run_cli(tmp_path, src)
    assert r.returncode != 0
    assert "a.json" in r.stdout + r.stderr
