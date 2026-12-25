from contextlib import contextmanager
import mysql.connector
from flask import current_app

@contextmanager
def connection():
    conn = mysql.connector.connect(**current_app.config["DB_CONFIG"])
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def query(sql, params=(), one=False):
    with connection() as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        result = cur.fetchone() if one else cur.fetchall()
        cur.close()
        return result

def execute(sql, params=()):
    with connection() as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        result = cur.lastrowid
        conn.commit()
        cur.close()
        return result
