#!/usr/bin/env python3
"""Atomic promoter for `<Name> - Redesigned.unl` -> `<Name>.unl`.

Per user-approved promotion workflow (overrides AGENTS.md §1 ONLY when explicitly run with --apply):
  - Strictly excludes `0 - Interview`, `0. Interview`, `0. Backup-Labs`, `scratch`.
  - Requires exact `(Original.unl, Original - Redesigned.unl)` pairs (refuses orphans unless allowed).
  - Strips trailing ` - Redesigned` from XML `<lab name="...">` so UI tabs show the clean original name.
  - Keeps fresh promoted `<lab id="...">` UUID (records `old_uuid -> new_uuid` map).
  - Validates full XML parse, preserves original uid:gid & mode, atomically replaces Original.unl,
    then deletes `Original - Redesigned.unl`.
  - Optionally remaps PNetLab SQLite `cluster_placements.placement_lab` (`old_uuid -> new_uuid`)
    and removes stale `lab_sessions` rows pointing at promoted lab paths whose UUID changed.

Usage:
  python3 promote-redesigned-labs.py --self-test
  python3 promote-redesigned-labs.py --root /opt/unetlab/labs --dry-run
  python3 promote-redesigned-labs.py --root /opt/unetlab/labs --apply --db-path /var/lib/pnetlab/db/pnetlab.db
"""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import xml.etree.ElementTree as ET

DEFAULT_EXCLUDES = (
    "0 - interview",
    "0. interview",
    "0. backup-labs",
    "scratch",
)
SUFFIX = " - Redesigned.unl"


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_pairs(root_dir, extra_excludes=()):
    ex = set(DEFAULT_EXCLUDES) | {e.lower() for e in extra_excludes}
    all_unls = {}
    for dp, dns, fns in os.walk(root_dir):
        dns[:] = sorted(d for d in dns if d.lower() not in ex)
        for fn in sorted(fns):
            if not fn.lower().endswith(".unl"):
                continue
            fp = os.path.join(dp, fn)
            rel = os.path.relpath(fp, root_dir).replace("\\", "/")
            all_unls[rel] = fp

    pairs = []
    orphans = []
    for rel, fp in sorted(all_unls.items()):
        if rel.endswith(SUFFIX):
            orig_rel = rel[: -len(SUFFIX)] + ".unl"
            if orig_rel in all_unls:
                pairs.append((orig_rel, all_unls[orig_rel], rel, fp))
            else:
                orphans.append(rel)
    return pairs, orphans


def _clean_lab_name(red_name, orig_name):
    rn = (red_name or "").strip()
    if rn.endswith(" - Redesigned"):
        return rn[: -len(" - Redesigned")]
    if (orig_name or "").strip():
        return orig_name.strip()
    return rn


def _interview_hashes(root_dir):
    out = {}
    for sub in ("0 - Interview", "0. Interview"):
        sp = os.path.join(root_dir, sub)
        if not os.path.isdir(sp):
            continue
        for dp, _, fns in os.walk(sp):
            for fn in sorted(fns):
                if fn.lower().endswith(".unl"):
                    fp = os.path.join(dp, fn)
                    out[os.path.relpath(fp, root_dir).replace("\\", "/")] = _sha256_file(fp)
    return out


def promote_root(root_dir, apply=False, db_path="", clear_stale_sessions=False, uuid_map_out="", extra_excludes=()):
    pairs, orphans = _find_pairs(root_dir, extra_excludes=extra_excludes)
    if orphans:
        raise RuntimeError(f"Refusing to proceed: {len(orphans)} orphan *- Redesigned.unl found: {orphans[:5]}")

    int_before = _interview_hashes(root_dir)
    uuid_map = {}
    renamed = 0
    names_stripped = 0
    errors = []

    if not apply:
        print(f"DRY_RUN ROOT={root_dir} PAIRS={len(pairs)} ORPHANS=0 INTERVIEW_UNL={len(int_before)}")
        return {"pairs": len(pairs), "renamed": 0, "names_stripped": 0, "uuid_map": {}}

    for orig_rel, orig_fp, red_rel, red_fp in pairs:
        try:
            orig_rt = ET.parse(orig_fp).getroot()
            orig_uuid = (orig_rt.get("id") or "").strip()
            orig_name = (orig_rt.get("name") or "").strip()

            red_tree = ET.parse(red_fp)
            red_rt = red_tree.getroot()
            new_uuid = (red_rt.get("id") or "").strip()
            if not new_uuid:
                raise ValueError(f"Missing <lab id> in {red_rel}")
            cleaned_name = _clean_lab_name(red_rt.get("name") or "", orig_name)
            if cleaned_name != (red_rt.get("name") or ""):
                red_rt.set("name", cleaned_name)
                names_stripped += 1

            xml_out = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(red_rt, encoding="unicode") + "\n"
            # Full XML validity gate before touching the original file
            ET.fromstring(xml_out)

            st = os.stat(orig_fp)
            tmp_fp = orig_fp + f".promote.tmp.{os.getpid()}"
            with open(tmp_fp, "w", encoding="utf-8", newline="\n") as f:
                f.write(xml_out)
            try:
                os.chmod(tmp_fp, st.st_mode & 0o777)
                if hasattr(os, "chown"):
                    os.chown(tmp_fp, st.st_uid, st.st_gid)
            except OSError:
                pass
            os.replace(tmp_fp, orig_fp)
            os.remove(red_fp)
            if orig_uuid and orig_uuid != new_uuid:
                uuid_map[orig_uuid] = {"new_uuid": new_uuid, "rel_path": orig_rel}
            renamed += 1
        except Exception as e:
            errors.append((orig_rel, str(e)))
            break

    if errors:
        raise RuntimeError(f"Promotion aborted at {errors[0][0]}: {errors[0][1]} (completed={renamed})")

    int_after = _interview_hashes(root_dir)
    if int_before != int_after:
        raise RuntimeError("CRITICAL: Interview folder hash changed during promotion!")

    if uuid_map_out:
        os.makedirs(os.path.dirname(os.path.abspath(uuid_map_out)), exist_ok=True)
        with open(uuid_map_out, "w", encoding="utf-8") as f:
            json.dump(uuid_map, f, indent=2, sort_keys=True)

    db_stats = {"placements_remapped": 0, "placements_unchanged": 0, "sessions_cleared": 0}
    if db_path and os.path.isfile(db_path):
        db_st = os.stat(db_path)
        con = sqlite3.connect(db_path)
        try:
            tbls = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "cluster_placements" in tbls and uuid_map:
                rows = con.execute("SELECT DISTINCT placement_lab FROM cluster_placements").fetchall()
                for (old_lid,) in rows:
                    if old_lid in uuid_map:
                        new_lid = uuid_map[old_lid]["new_uuid"]
                        cur = con.execute(
                            "UPDATE cluster_placements SET placement_lab = ? WHERE placement_lab = ?",
                            (new_lid, old_lid),
                        )
                        db_stats["placements_remapped"] += cur.rowcount
                    else:
                        cnt = con.execute(
                            "SELECT COUNT(*) FROM cluster_placements WHERE placement_lab = ?",
                            (old_lid,),
                        ).fetchone()[0]
                        db_stats["placements_unchanged"] += cnt
            if clear_stale_sessions and "lab_sessions" in tbls and uuid_map:
                old_lids = list(uuid_map.keys())
                # Only clear sessions with 0 running nodes and not currently pinned in users.lab_session
                active_user_sids = set()
                if "users" in tbls:
                    ucols = {r[1] for r in con.execute("PRAGMA table_info(users)").fetchall()}
                    if "lab_session" in ucols:
                        active_user_sids = {
                            r[0] for r in con.execute("SELECT lab_session FROM users WHERE lab_session IS NOT NULL").fetchall()
                        }
                for sid, slid, spath in con.execute(
                    "SELECT lab_session_id, lab_session_lid, lab_session_path FROM lab_sessions"
                ).fetchall():
                    if slid in old_lids and sid not in active_user_sids:
                        running = 0
                        if "node_sessions" in tbls:
                            running = con.execute(
                                "SELECT COUNT(*) FROM node_sessions WHERE node_session_lab = ? AND node_session_running = 1",
                                (sid,),
                            ).fetchone()[0]
                        if running == 0:
                            con.execute("DELETE FROM node_sessions WHERE node_session_lab = ?", (sid,))
                            con.execute("DELETE FROM lab_sessions WHERE lab_session_id = ?", (sid,))
                            db_stats["sessions_cleared"] += 1
                    elif spath and spath.endswith(SUFFIX):
                        new_lids = {v["new_uuid"]: v["rel_path"] for v in uuid_map.values()}
                        if slid in new_lids:
                            new_spath = spath[: -len(SUFFIX)] + ".unl"
                            con.execute(
                                "UPDATE lab_sessions SET lab_session_path = ? WHERE lab_session_id = ?",
                                (new_spath, sid),
                            )
                            db_stats["sessions_relinked"] = db_stats.get("sessions_relinked", 0) + 1
            con.commit()
        finally:
            con.close()
        for suffix in ("", "-wal", "-shm"):
            p = db_path + suffix
            if os.path.exists(p) and hasattr(os, "chown"):
                try:
                    os.chown(p, db_st.st_uid, db_st.st_gid)
                except OSError:
                    pass

    print(
        f"PROMOTED ROOT={root_dir} RENAMED={renamed} NAMES_STRIPPED={names_stripped} "
        f"UUIDS_MAPPED={len(uuid_map)} INTERVIEW_INTACT={len(int_after)} DB={db_stats}"
    )
    return {
        "pairs": len(pairs),
        "renamed": renamed,
        "names_stripped": names_stripped,
        "uuid_map": uuid_map,
        "interview_intact": len(int_after),
        "db_stats": db_stats,
    }


def run_self_test():
    with tempfile.TemporaryDirectory() as td:
        lab_dir = os.path.join(td, "1 - EI", "LabA")
        int_dir = os.path.join(td, "0 - Interview", "IntLab")
        os.makedirs(lab_dir)
        os.makedirs(int_dir)
        orig_p = os.path.join(lab_dir, "LabA.unl")
        red_p = os.path.join(lab_dir, "LabA - Redesigned.unl")
        int_p = os.path.join(int_dir, "KeepMe.unl")
        int_red_p = os.path.join(int_dir, "KeepMe - Redesigned.unl")
        with open(orig_p, "w", encoding="utf-8") as f:
            f.write('<lab id="11111111-1111-1111-1111-111111111111" name="LabA"><topology/></lab>')
        with open(red_p, "w", encoding="utf-8") as f:
            f.write('<lab id="22222222-2222-2222-2222-222222222222" name="LabA - Redesigned"><topology><nodes/></topology></lab>')
        with open(int_p, "w", encoding="utf-8") as f:
            f.write('<lab id="33333333-3333-3333-3333-333333333333" name="KeepMe"><topology/></lab>')
        with open(int_red_p, "w", encoding="utf-8") as f:
            f.write('<lab id="44444444-4444-4444-4444-444444444444" name="KeepMe - Redesigned"><topology/></lab>')

        db_p = os.path.join(td, "pnetlab.db")
        con = sqlite3.connect(db_p)
        con.execute("CREATE TABLE cluster_placements (placement_lab TEXT, placement_nid INTEGER, placement_host INTEGER)")
        con.execute("INSERT INTO cluster_placements VALUES ('11111111-1111-1111-1111-111111111111', 1, 2)")
        con.execute("INSERT INTO cluster_placements VALUES ('33333333-3333-3333-3333-333333333333', 1, 1)")
        con.execute("CREATE TABLE lab_sessions (lab_session_id INTEGER, lab_session_lid TEXT, lab_session_path TEXT)")
        con.execute("INSERT INTO lab_sessions VALUES (1, '11111111-1111-1111-1111-111111111111', '/1 - EI/LabA/LabA.unl')")
        con.execute("CREATE TABLE node_sessions (node_session_id INTEGER, node_session_lab INTEGER, node_session_running INTEGER)")
        con.execute("INSERT INTO node_sessions VALUES (10, 1, 0)")
        con.execute("CREATE TABLE users (username TEXT, lab_session INTEGER)")
        con.execute("INSERT INTO users VALUES ('admin', NULL)")
        con.commit()
        con.close()

        res = promote_root(td, apply=True, db_path=db_p, clear_stale_sessions=True)
        assert res["renamed"] == 1 and res["names_stripped"] == 1
        assert not os.path.exists(red_p), "Redesigned file was not removed"
        assert os.path.exists(int_p) and os.path.exists(int_red_p), "Interview folder was touched!"
        rt = ET.parse(orig_p).getroot()
        assert rt.get("id") == "22222222-2222-2222-2222-222222222222"
        assert rt.get("name") == "LabA"
        assert rt.find("topology/nodes") is not None

        con = sqlite3.connect(db_p)
        pls = sorted(con.execute("SELECT placement_lab, placement_nid, placement_host FROM cluster_placements").fetchall())
        assert pls == [
            ("22222222-2222-2222-2222-222222222222", 1, 2),
            ("33333333-3333-3333-3333-333333333333", 1, 1),
        ], f"Placement remap failed: {pls}"
        assert con.execute("SELECT COUNT(*) FROM lab_sessions").fetchone()[0] == 0
        con.close()
    print("[PASS] promote-redesigned-labs.py self-tests passed (atomic replace, <lab name> strip, Interview guard, DB remap, stale session cleanup).")


def main():
    ap = argparse.ArgumentParser(description="Atomically promote *- Redesigned.unl -> *.unl")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--root", default="/opt/unetlab/labs")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--db-path", default="")
    ap.add_argument("--clear-stale-sessions", action="store_true")
    ap.add_argument("--uuid-map-out", default="")
    ap.add_argument("--exclude", action="append", default=[])
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return
    if not args.dry_run and not args.apply:
        print("Specify --self-test, --dry-run, or --apply.", file=sys.stderr)
        sys.exit(2)
    promote_root(
        args.root,
        apply=args.apply,
        db_path=args.db_path,
        clear_stale_sessions=args.clear_stale_sessions,
        uuid_map_out=args.uuid_map_out,
        extra_excludes=args.exclude,
    )


if __name__ == "__main__":
    main()
