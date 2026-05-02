-- ============================================================
--  PhoneBook Extended Stored Procedures  (TSIS 1)
--  New procedures only — do NOT duplicate Practice 7/8 objects.
-- ============================================================

-- ------------------------------------------------------------
-- 1. add_phone(contact_name, phone, type)
--    Adds a phone number to an existing contact.
--    Looks up contact by "first_name last_name" (case-insensitive).
-- ------------------------------------------------------------
CREATE OR REPLACE PROCEDURE add_phone(
    p_contact_name VARCHAR,
    p_phone        VARCHAR,
    p_type         VARCHAR
)
LANGUAGE plpgsql AS $$
DECLARE
    v_contact_id INTEGER;
    v_first      VARCHAR;
    v_last       VARCHAR;
BEGIN
    -- split on first space
    v_first := split_part(trim(p_contact_name), ' ', 1);
    v_last  := split_part(trim(p_contact_name), ' ', 2);

    SELECT id INTO v_contact_id
    FROM contacts
    WHERE lower(first_name) = lower(v_first)
      AND lower(last_name)  = lower(v_last)
    LIMIT 1;

    IF v_contact_id IS NULL THEN
        RAISE EXCEPTION 'Contact "%" not found.', p_contact_name;
    END IF;

    IF p_type NOT IN ('home', 'work', 'mobile') THEN
        RAISE EXCEPTION 'Phone type must be home, work, or mobile. Got: "%"', p_type;
    END IF;

    INSERT INTO phones (contact_id, phone, type)
    VALUES (v_contact_id, p_phone, p_type);

    RAISE NOTICE 'Phone % (%) added to contact %.', p_phone, p_type, p_contact_name;
END;
$$;


-- ------------------------------------------------------------
-- 2. move_to_group(contact_name, group_name)
--    Moves a contact to a group; creates the group if missing.
-- ------------------------------------------------------------
CREATE OR REPLACE PROCEDURE move_to_group(
    p_contact_name VARCHAR,
    p_group_name   VARCHAR
)
LANGUAGE plpgsql AS $$
DECLARE
    v_contact_id INTEGER;
    v_group_id   INTEGER;
    v_first      VARCHAR;
    v_last       VARCHAR;
BEGIN
    v_first := split_part(trim(p_contact_name), ' ', 1);
    v_last  := split_part(trim(p_contact_name), ' ', 2);

    SELECT id INTO v_contact_id
    FROM contacts
    WHERE lower(first_name) = lower(v_first)
      AND lower(last_name)  = lower(v_last)
    LIMIT 1;

    IF v_contact_id IS NULL THEN
        RAISE EXCEPTION 'Contact "%" not found.', p_contact_name;
    END IF;

    -- Get or create group
    SELECT id INTO v_group_id FROM groups WHERE lower(name) = lower(p_group_name);
    IF v_group_id IS NULL THEN
        INSERT INTO groups (name) VALUES (initcap(p_group_name)) RETURNING id INTO v_group_id;
        RAISE NOTICE 'Group "%" created.', p_group_name;
    END IF;

    UPDATE contacts SET group_id = v_group_id WHERE id = v_contact_id;
    RAISE NOTICE 'Contact "%" moved to group "%".', p_contact_name, p_group_name;
END;
$$;


-- ------------------------------------------------------------
-- 3. search_contacts(query TEXT) → TABLE
--    Extended pattern-search: name, email, ALL phones in phones table.
--    Replaces / extends the Practice 8 pattern-search function.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION search_contacts(p_query TEXT)
RETURNS TABLE (
    id         INTEGER,
    first_name VARCHAR,
    last_name  VARCHAR,
    email      VARCHAR,
    birthday   DATE,
    group_name VARCHAR,
    phones     TEXT
)
LANGUAGE plpgsql AS $$
BEGIN
    RETURN QUERY
    SELECT
        c.id,
        c.first_name,
        c.last_name,
        c.email,
        c.birthday,
        g.name  AS group_name,
        string_agg(p.phone || ' (' || COALESCE(p.type, '?') || ')', ', ') AS phones
    FROM contacts c
    LEFT JOIN groups g ON g.id = c.group_id
    LEFT JOIN phones p ON p.contact_id = c.id
    WHERE
        lower(c.first_name || ' ' || c.last_name) LIKE '%' || lower(p_query) || '%'
        OR lower(COALESCE(c.email, ''))             LIKE '%' || lower(p_query) || '%'
        OR lower(COALESCE(p.phone, ''))             LIKE '%' || lower(p_query) || '%'
    GROUP BY c.id, c.first_name, c.last_name, c.email, c.birthday, g.name
    ORDER BY c.last_name, c.first_name;
END;
$$;
