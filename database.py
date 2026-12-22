
import sqlite3
import hashlib
import secrets
import hmac
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).resolve().parent / "genai_studio.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            password_salt TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL,
            google_sub TEXT UNIQUE
        )
    """)

    # Safe migration for databases created before Google OAuth was added.
    user_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    if "google_sub" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google_sub "
            "ON users(google_sub)"
        )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS generation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            source_content TEXT NOT NULL,
            output_format TEXT NOT NULL,
            generated_content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)

    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google_sub "
        "ON users(google_sub)"
    )

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_history_user
        ON generation_history(user_id)
    """)

    conn.commit()
    conn.close()


def hash_password(password):
    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 600000
    )
    return password_hash.hex(), salt.hex()


def verify_password(password, stored_hash, stored_salt):
    salt = bytes.fromhex(stored_salt)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 600000
    )
    return hmac.compare_digest(password_hash.hex(), stored_hash)


def register_user(name, email, password):
    name = name.strip()
    email = email.strip().lower()

    if not name or not email or not password:
        return False, "All fields are required."

    if len(password) < 8:
        return False, "Password must be at least 8 characters."

    password_hash, password_salt = hash_password(password)
    conn = get_connection()

    try:
        conn.execute("""
            INSERT INTO users
            (name, email, password_hash, password_salt, role, created_at)
            VALUES (?, ?, ?, ?, 'user', ?)
        """, (
            name, email, password_hash, password_salt,
            datetime.now().isoformat(timespec="seconds")
        ))
        conn.commit()
        return True, "Registration successful!"

    except sqlite3.IntegrityError:
        return False, "This email is already registered."

    finally:
        conn.close()


def authenticate_user(email, password):
    conn = get_connection()
    user = conn.execute(
        "SELECT * FROM users WHERE email = ?",
        (email.strip().lower(),)
    ).fetchone()
    conn.close()

    if user and verify_password(
        password, user["password_hash"], user["password_salt"]
    ):
        return dict(user)

    return None


def save_generation(user_id, source_content, output_format, generated_content):
    conn = get_connection()
    conn.execute("""
        INSERT INTO generation_history
        (user_id, source_content, output_format, generated_content, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (
        user_id, source_content, output_format, generated_content,
        datetime.now().isoformat(timespec="seconds")
    ))
    conn.commit()
    conn.close()


def get_user_history(user_id):
    conn = get_connection()
    history = conn.execute("""
        SELECT * FROM generation_history
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,)).fetchall()
    conn.close()
    return [dict(item) for item in history]


def get_user_profile(user_id):
    conn = get_connection()
    user = conn.execute("""
        SELECT id, name, email, role, created_at
        FROM users WHERE id = ?
    """, (user_id,)).fetchone()
    conn.close()
    return dict(user) if user else None


def update_user_profile(user_id, name):
    name = name.strip()
    if not name:
        return False

    conn = get_connection()
    conn.execute(
        "UPDATE users SET name = ? WHERE id = ?",
        (name, user_id)
    )
    conn.commit()
    conn.close()
    return True


def get_all_users():
    conn = get_connection()
    users = conn.execute("""
        SELECT id, name, email, role, created_at
        FROM users ORDER BY id DESC
    """).fetchall()
    conn.close()
    return [dict(user) for user in users]



def get_or_create_google_user(google_sub, name, email):
    """Find or create a local user linked to Google's stable OIDC subject."""
    google_sub = (google_sub or "").strip()
    name = (name or "").strip()
    email = (email or "").strip().lower()

    if not google_sub or not email or not name:
        raise ValueError("Google did not provide the required account details.")

    conn = get_connection()
    try:
        user = conn.execute(
            "SELECT * FROM users WHERE google_sub = ?",
            (google_sub,)
        ).fetchone()

        if user:
            # Keep the local profile name if the user has edited it.
            conn.execute(
                "UPDATE users SET email = ? WHERE id = ?",
                (email, user["id"])
            )
            conn.commit()
            return dict(conn.execute(
                "SELECT * FROM users WHERE id = ?", (user["id"],)
            ).fetchone())

        # Link an existing account only when the Google email matches.
        user = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()

        if user:
            conn.execute(
                "UPDATE users SET google_sub = ? WHERE id = ?",
                (google_sub, user["id"])
            )
            conn.commit()
            return dict(conn.execute(
                "SELECT * FROM users WHERE id = ?", (user["id"],)
            ).fetchone())

        now = datetime.now().isoformat(timespec="seconds")
        conn.execute("""
            INSERT INTO users
            (name, email, password_hash, password_salt, role, created_at, google_sub)
            VALUES (?, ?, '', '', 'user', ?, ?)
        """, (name, email, now, google_sub))
        conn.commit()
        user_id = conn.execute(
            "SELECT id FROM users WHERE google_sub = ?", (google_sub,)
        ).fetchone()["id"]
        return dict(conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone())
    finally:
        conn.close()


def ensure_admin_account(name, email, password):
    """Create the configured administrator once, or promote its matching account."""
    name = (name or "Administrator").strip() or "Administrator"
    email = (email or "").strip().lower()
    if not email or not password:
        raise ValueError("Admin email and password must be configured.")

    conn = get_connection()
    try:
        existing = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()

        if existing is None:
            password_hash, password_salt = hash_password(password)
            conn.execute(
                """
                INSERT INTO users
                (name, email, password_hash, password_salt, role, created_at)
                VALUES (?, ?, ?, ?, 'admin', ?)
                """,
                (
                    name,
                    email,
                    password_hash,
                    password_salt,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
        elif existing["role"] != "admin":
            password_hash, password_salt = hash_password(password)
            conn.execute(
                """
                UPDATE users
                SET name = ?, password_hash = ?, password_salt = ?, role = 'admin'
                WHERE id = ?
                """,
                (name, password_hash, password_salt, existing["id"]),
            )

        conn.commit()
    finally:
        conn.close()

    
    conn.close()


def ensure_admin_role(admin_email):
    """Grant admin role only to the email configured by the app owner."""
    admin_email = (admin_email or "").strip().lower()

    if not admin_email:
        return False

    conn = get_connection()

    try:
        cursor = conn.execute(
            "UPDATE users SET role = 'admin' WHERE email = ?",
            (admin_email,)
        )
        conn.commit()
        return cursor.rowcount > 0

    finally:
        conn.close()
