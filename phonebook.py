"""
PhoneBook Extended — TSIS 1
Builds on Practice 7 (CRUD, CSV) and Practice 8 (pattern-search, upsert,
pagination, delete procedures).  Only NEW features are implemented here.
"""

import csv
import json
import os
from datetime import date, datetime

import psycopg2
from psycopg2.extras import RealDictCursor

from connect import get_connection

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _run_sql_file(path: str) -> None:
    """Execute a .sql file against the database."""
    with open(path, "r", encoding="utf-8") as f:
        sql = f.read()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        print(f"✅  {os.path.basename(path)} applied.")
    finally:
        conn.close()


def _json_serial(obj):
    """JSON serializer for objects not serializable by default."""
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")


def _print_contacts(rows: list[dict]) -> None:
    if not rows:
        print("  (no contacts found)")
        return
    sep = "─" * 80
    print(sep)
    for r in rows:
        print(f"  [{r['id']}] {r['first_name']} {r['last_name']}")
        print(f"       Email   : {r.get('email') or '—'}")
        print(f"       Birthday: {r.get('birthday') or '—'}")
        print(f"       Group   : {r.get('group_name') or '—'}")
        print(f"       Phones  : {r.get('phones') or '—'}")
    print(sep)


def _get_groups(conn) -> list[dict]:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT id, name FROM groups ORDER BY name;")
        return cur.fetchall()


def _get_or_create_group(conn, group_name: str) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM groups WHERE lower(name)=lower(%s);", (group_name,))
        row = cur.fetchone()
        if row:
            return row[0]
        cur.execute(
            "INSERT INTO groups (name) VALUES (%s) ON CONFLICT (name) DO UPDATE SET name=EXCLUDED.name RETURNING id;",
            (group_name.strip().title(),)
        )
        return cur.fetchone()[0]


def _get_or_create_contact(conn, first: str, last: str, email: str | None,
                            birthday: str | None, group_id: int | None) -> tuple[int, bool]:
    """Returns (contact_id, created:bool)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM contacts WHERE lower(first_name)=lower(%s) AND lower(last_name)=lower(%s);",
            (first, last)
        )
        row = cur.fetchone()
        if row:
            return row[0], False
        cur.execute(
            """INSERT INTO contacts (first_name, last_name, email, birthday, group_id)
               VALUES (%s, %s, %s, %s, %s) RETURNING id;""",
            (first, last, email or None, birthday or None, group_id)
        )
        return cur.fetchone()[0], True


def _add_phone_direct(conn, contact_id: int, phone: str, ptype: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO phones (contact_id, phone, type) VALUES (%s, %s, %s);",
            (contact_id, phone, ptype)
        )


# ─────────────────────────────────────────────────────────────────────────────
# 3.1  Schema initialisation
# ─────────────────────────────────────────────────────────────────────────────

def init_schema() -> None:
    """Apply schema.sql and procedures.sql."""
    base = os.path.dirname(__file__)
    _run_sql_file(os.path.join(base, "schema.sql"))
    _run_sql_file(os.path.join(base, "procedures.sql"))


# ─────────────────────────────────────────────────────────────────────────────
# 3.2  Advanced Console Search & Filter
# ─────────────────────────────────────────────────────────────────────────────

def filter_by_group() -> None:
    conn = get_connection()
    try:
        groups = _get_groups(conn)
        if not groups:
            print("No groups found.")
            return
        print("\n  Available groups:")
        for g in groups:
            print(f"    {g['id']}. {g['name']}")
        choice = input("  Enter group name (or ID): ").strip()

        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT c.id, c.first_name, c.last_name, c.email, c.birthday,
                       g.name AS group_name,
                       string_agg(p.phone || ' (' || COALESCE(p.type,'?') || ')', ', ') AS phones
                FROM contacts c
                LEFT JOIN groups g ON g.id = c.group_id
                LEFT JOIN phones p ON p.contact_id = c.id
                WHERE lower(g.name) = lower(%s) OR g.id::text = %s
                GROUP BY c.id, c.first_name, c.last_name, c.email, c.birthday, g.name
                ORDER BY c.last_name, c.first_name;
                """,
                (choice, choice)
            )
            rows = cur.fetchall()
        print(f"\n  Contacts in group matching '{choice}':")
        _print_contacts(rows)
    finally:
        conn.close()


def search_by_email() -> None:
    query = input("  Email fragment to search: ").strip()
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT c.id, c.first_name, c.last_name, c.email, c.birthday,
                       g.name AS group_name,
                       string_agg(p.phone || ' (' || COALESCE(p.type,'?') || ')', ', ') AS phones
                FROM contacts c
                LEFT JOIN groups g ON g.id = c.group_id
                LEFT JOIN phones p ON p.contact_id = c.id
                WHERE lower(COALESCE(c.email,'')) LIKE %s
                GROUP BY c.id, c.first_name, c.last_name, c.email, c.birthday, g.name
                ORDER BY c.last_name, c.first_name;
                """,
                (f"%{query.lower()}%",)
            )
            rows = cur.fetchall()
        print(f"\n  Results for email containing '{query}':")
        _print_contacts(rows)
    finally:
        conn.close()


def sorted_contact_list() -> None:
    print("\n  Sort by: (1) Name  (2) Birthday  (3) Date Added")
    choice = input("  Choice [1]: ").strip() or "1"
    order_map = {"1": "c.last_name, c.first_name", "2": "c.birthday NULLS LAST", "3": "c.created_at"}
    order_clause = order_map.get(choice, "c.last_name, c.first_name")

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT c.id, c.first_name, c.last_name, c.email, c.birthday,
                       g.name AS group_name,
                       string_agg(p.phone || ' (' || COALESCE(p.type,'?') || ')', ', ') AS phones
                FROM contacts c
                LEFT JOIN groups g ON g.id = c.group_id
                LEFT JOIN phones p ON p.contact_id = c.id
                GROUP BY c.id, c.first_name, c.last_name, c.email, c.birthday, g.name, c.created_at
                ORDER BY {order_clause};
                """
            )
            rows = cur.fetchall()
        _print_contacts(rows)
    finally:
        conn.close()


def paginated_browse() -> None:
    """Interactive paginated contact browser using the DB pagination function from Practice 8."""
    page_size = 5
    offset = 0
    conn = get_connection()
    try:
        while True:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # Use the Practice 8 paginated function if it exists, else fall back
                try:
                    cur.execute("SELECT * FROM get_contacts_paginated(%s, %s);", (page_size, offset))
                except Exception:
                    conn.rollback()
                    cur.execute(
                        """
                        SELECT c.id, c.first_name, c.last_name, c.email, c.birthday,
                               g.name AS group_name,
                               string_agg(p.phone || ' (' || COALESCE(p.type,'?') || ')', ', ') AS phones
                        FROM contacts c
                        LEFT JOIN groups g ON g.id = c.group_id
                        LEFT JOIN phones p ON p.contact_id = c.id
                        GROUP BY c.id, c.first_name, c.last_name, c.email, c.birthday, g.name
                        ORDER BY c.last_name, c.first_name
                        LIMIT %s OFFSET %s;
                        """,
                        (page_size, offset)
                    )
                rows = cur.fetchall()

            page_num = offset // page_size + 1
            print(f"\n  ── Page {page_num} (showing {len(rows)} contacts) ──")
            _print_contacts(rows)

            if not rows:
                print("  No more contacts.")

            nav = input("  [n]ext  [p]rev  [q]uit: ").strip().lower()
            if nav == "n":
                if rows:
                    offset += page_size
                else:
                    print("  Already at the last page.")
            elif nav == "p":
                offset = max(0, offset - page_size)
            elif nav == "q":
                break
    finally:
        conn.close()


def advanced_search() -> None:
    """Use the DB search_contacts() function that searches name + email + all phones."""
    query = input("  Search (name / email / phone): ").strip()
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM search_contacts(%s);", (query,))
            rows = cur.fetchall()
        print(f"\n  Results for '{query}':")
        _print_contacts(rows)
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 3.3  Import / Export
# ─────────────────────────────────────────────────────────────────────────────

def export_to_json(filepath: str = "contacts_export.json") -> None:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT c.id, c.first_name, c.last_name, c.email, c.birthday,
                       g.name AS group_name,
                       json_agg(
                           json_build_object('phone', p.phone, 'type', p.type)
                       ) FILTER (WHERE p.id IS NOT NULL) AS phones
                FROM contacts c
                LEFT JOIN groups g ON g.id = c.group_id
                LEFT JOIN phones p ON p.contact_id = c.id
                GROUP BY c.id, c.first_name, c.last_name, c.email, c.birthday, g.name
                ORDER BY c.last_name, c.first_name;
                """
            )
            rows = [dict(r) for r in cur.fetchall()]

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, default=_json_serial, ensure_ascii=False)
        print(f"✅  Exported {len(rows)} contacts to {filepath}")
    finally:
        conn.close()


def import_from_json(filepath: str = "contacts_export.json") -> None:
    if not os.path.exists(filepath):
        print(f"  File not found: {filepath}")
        return

    with open(filepath, "r", encoding="utf-8") as f:
        records = json.load(f)

    conn = get_connection()
    inserted = skipped = overwritten = 0
    try:
        for rec in records:
            first = rec.get("first_name", "").strip()
            last  = rec.get("last_name", "").strip()
            if not first or not last:
                continue

            group_name = rec.get("group_name")
            group_id = _get_or_create_group(conn, group_name) if group_name else None

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM contacts WHERE lower(first_name)=lower(%s) AND lower(last_name)=lower(%s);",
                    (first, last)
                )
                existing = cur.fetchone()

            if existing:
                action = input(
                    f"  Duplicate: {first} {last}. [s]kip / [o]verwrite? "
                ).strip().lower()
                if action != "o":
                    skipped += 1
                    continue
                # overwrite
                with conn.cursor() as cur:
                    cur.execute(
                        """UPDATE contacts SET email=%s, birthday=%s, group_id=%s
                           WHERE id=%s;""",
                        (rec.get("email"), rec.get("birthday"), group_id, existing[0])
                    )
                    cur.execute("DELETE FROM phones WHERE contact_id=%s;", (existing[0],))
                    for ph in (rec.get("phones") or []):
                        cur.execute(
                            "INSERT INTO phones (contact_id, phone, type) VALUES (%s, %s, %s);",
                            (existing[0], ph.get("phone"), ph.get("type"))
                        )
                overwritten += 1
            else:
                with conn.cursor() as cur:
                    cur.execute(
                        """INSERT INTO contacts (first_name, last_name, email, birthday, group_id)
                           VALUES (%s, %s, %s, %s, %s) RETURNING id;""",
                        (first, last, rec.get("email"), rec.get("birthday"), group_id)
                    )
                    cid = cur.fetchone()[0]
                    for ph in (rec.get("phones") or []):
                        cur.execute(
                            "INSERT INTO phones (contact_id, phone, type) VALUES (%s, %s, %s);",
                            (cid, ph.get("phone"), ph.get("type"))
                        )
                inserted += 1

        conn.commit()
        print(f"✅  JSON import done — inserted: {inserted}, overwritten: {overwritten}, skipped: {skipped}")
    except Exception as e:
        conn.rollback()
        print(f"❌  Import failed: {e}")
    finally:
        conn.close()


def import_from_csv(filepath: str = "contacts.csv") -> None:
    """Extended CSV importer — handles email, birthday, group, phone_type."""
    if not os.path.exists(filepath):
        print(f"  File not found: {filepath}")
        return

    conn = get_connection()
    inserted = skipped = 0
    try:
        with open(filepath, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                first = row.get("first_name", "").strip()
                last  = row.get("last_name",  "").strip()
                if not first or not last:
                    continue

                group_name = row.get("group", "").strip() or "Other"
                group_id   = _get_or_create_group(conn, group_name)

                cid, created = _get_or_create_contact(
                    conn, first, last,
                    row.get("email", "").strip() or None,
                    row.get("birthday", "").strip() or None,
                    group_id
                )

                phone = row.get("phone", "").strip()
                ptype = row.get("phone_type", "mobile").strip().lower()
                if ptype not in ("home", "work", "mobile"):
                    ptype = "mobile"

                if phone:
                    # avoid duplicate phone numbers for the same contact
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT 1 FROM phones WHERE contact_id=%s AND phone=%s;",
                            (cid, phone)
                        )
                        if not cur.fetchone():
                            _add_phone_direct(conn, cid, phone, ptype)

                if created:
                    inserted += 1
                else:
                    skipped += 1   # contact already existed; phone may still be new

        conn.commit()
        print(f"✅  CSV import done — new contacts: {inserted}, existing: {skipped}")
    except Exception as e:
        conn.rollback()
        print(f"❌  CSV import failed: {e}")
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 3.4  Stored Procedure Wrappers
# ─────────────────────────────────────────────────────────────────────────────

def call_add_phone() -> None:
    name  = input("  Contact full name (First Last): ").strip()
    phone = input("  Phone number: ").strip()
    ptype = input("  Type (home / work / mobile): ").strip().lower()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("CALL add_phone(%s, %s, %s);", (name, phone, ptype))
        conn.commit()
        print("✅  Phone added.")
    except Exception as e:
        conn.rollback()
        print(f"❌  {e}")
    finally:
        conn.close()


def call_move_to_group() -> None:
    name  = input("  Contact full name (First Last): ").strip()
    group = input("  Destination group name: ").strip()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("CALL move_to_group(%s, %s);", (name, group))
        conn.commit()
        print("✅  Contact moved.")
    except Exception as e:
        conn.rollback()
        print(f"❌  {e}")
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Main Menu
# ─────────────────────────────────────────────────────────────────────────────

MENU = """
╔══════════════════════════════════════════╗
║       PhoneBook Extended  (TSIS 1)       ║
╠══════════════════════════════════════════╣
║  SEARCH & FILTER                         ║
║   1. Filter contacts by group            ║
║   2. Search by email                     ║
║   3. Advanced search (name/email/phone)  ║
║   4. Show all contacts (sorted)          ║
║   5. Browse contacts (paginated)         ║
╠══════════════════════════════════════════╣
║  IMPORT / EXPORT                         ║
║   6. Import from CSV                     ║
║   7. Export to JSON                      ║
║   8. Import from JSON                    ║
╠══════════════════════════════════════════╣
║  STORED PROCEDURES                       ║
║   9. Add phone to contact                ║
║  10. Move contact to group               ║
╠══════════════════════════════════════════╣
║   0. Exit                                ║
╚══════════════════════════════════════════╝
"""

ACTIONS = {
    "1": filter_by_group,
    "2": search_by_email,
    "3": advanced_search,
    "4": sorted_contact_list,
    "5": paginated_browse,
    "6": lambda: import_from_csv(input("  CSV file path [contacts.csv]: ").strip() or "contacts.csv"),
    "7": lambda: export_to_json(input("  Output JSON path [contacts_export.json]: ").strip() or "contacts_export.json"),
    "8": lambda: import_from_json(input("  JSON file path [contacts_export.json]: ").strip() or "contacts_export.json"),
    "9": call_add_phone,
    "10": call_move_to_group,
}


def main() -> None:
    print("\n  Initialising database schema and procedures…")
    try:
        init_schema()
    except Exception as e:
        print(f"  ⚠️  Schema init skipped: {e}")

    while True:
        print(MENU)
        choice = input("  Choice: ").strip()
        if choice == "0":
            print("  Bye!")
            break
        action = ACTIONS.get(choice)
        if action:
            try:
                action()
            except KeyboardInterrupt:
                print("\n  (cancelled)")
        else:
            print("  ❓  Unknown option. Try again.")


if __name__ == "__main__":
    main()
