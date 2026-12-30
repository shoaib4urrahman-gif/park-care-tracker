CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('citizen', 'staff', 'admin'))
);

CREATE TABLE IF NOT EXISTS complaints (
    id TEXT PRIMARY KEY,
    citizen_id INTEGER NOT NULL REFERENCES users(id),
    park TEXT NOT NULL,
    location TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    photo BLOB,
    priority TEXT NOT NULL DEFAULT 'Normal' CHECK (priority IN ('Low', 'Normal', 'High', 'Urgent')),
    status TEXT NOT NULL DEFAULT 'Registered' CHECK (status IN ('Registered', 'Assigned', 'In Progress', 'Resolved')),
    staff_id INTEGER REFERENCES users(id),
    merged_into TEXT REFERENCES complaints(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT,
    CHECK (merged_into IS NULL OR merged_into <> id)
);

CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY,
    complaint_id TEXT NOT NULL REFERENCES complaints(id),
    status TEXT NOT NULL,
    remark TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS complaints_staff ON complaints(staff_id);
CREATE INDEX IF NOT EXISTS complaints_citizen ON complaints(citizen_id);
CREATE INDEX IF NOT EXISTS complaints_merge ON complaints(merged_into);
CREATE INDEX IF NOT EXISTS history_complaint ON history(complaint_id, id);
