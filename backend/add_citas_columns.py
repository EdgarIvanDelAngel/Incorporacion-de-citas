import sqlite3
from pathlib import Path
DB = Path(__file__).parent / 'users.db'
if not DB.exists():
    print('Database file not found:', DB)
    raise SystemExit(1)
con = sqlite3.connect(str(DB))
cur = con.cursor()
cur.execute("PRAGMA table_info('citas')")
cols = [r[1] for r in cur.fetchall()]
print('Existing columns:', cols)
if 'estado' not in cols:
    print('Adding column estado')
    cur.execute("ALTER TABLE citas ADD COLUMN estado TEXT DEFAULT 'Pendiente'")
if 'reminder_sent' not in cols:
    print('Adding column reminder_sent')
    cur.execute("ALTER TABLE citas ADD COLUMN reminder_sent INTEGER DEFAULT 0")
con.commit()
con.close()
print('Done')
