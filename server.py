import os
import sqlite3
import datetime
import uuid
import secrets
import psycopg2
import psycopg2.extras
from flask import Flask, request, jsonify, render_template, redirect, url_for, flash

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)

# Check for Postgres URL (Vercel/Render)
POSTGRES_URL = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")

DB_PATH = os.path.join(os.path.dirname(__file__), 'licenses.db')

# Cloud/Vercel Fix: Check if we can write to the directory. If not, use /tmp (Only for SQLite)
if not POSTGRES_URL:
    try:
        test_path = os.path.join(os.path.dirname(__file__), '.write_check')
        with open(test_path, 'w') as f: f.write('check')
        os.remove(test_path)
    except OSError:
        DB_PATH = '/tmp/licenses.db'

def get_db_connection():
    if POSTGRES_URL:
        conn = psycopg2.connect(POSTGRES_URL)
        return conn
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

def init_db():
    conn = get_db_connection()
    c = conn.cursor()
    
    if POSTGRES_URL:
        # Postgres Syntax
        c.execute('''
            CREATE TABLE IF NOT EXISTS licenses (
                id SERIAL PRIMARY KEY,
                note TEXT,
                key_string TEXT UNIQUE NOT NULL,
                hwid TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expiration_date TIMESTAMP,
                is_active BOOLEAN DEFAULT TRUE,
                max_generations INTEGER DEFAULT 100,
                allowed_styles TEXT DEFAULT NULL
            )
        ''')
        conn.commit()
        # Migration for Postgres
        try:
            c.execute("ALTER TABLE licenses ADD COLUMN allowed_styles TEXT DEFAULT NULL")
            conn.commit()
        except Exception:
            conn.rollback() # Ignore if exists or other error

    else:
        # SQLite Syntax
        c.execute('''
            CREATE TABLE IF NOT EXISTS licenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                note TEXT,
                key_string TEXT UNIQUE NOT NULL,
                hwid TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                expiration_date DATETIME,
                is_active BOOLEAN DEFAULT 1,
                max_generations INTEGER DEFAULT 100,
                current_generations INTEGER DEFAULT 0,
                allowed_styles TEXT DEFAULT NULL
            )
        ''')
        conn.commit()
        
        # Migration for SQLite (Safe check)
        try:
            c.execute("ALTER TABLE licenses ADD COLUMN allowed_styles TEXT DEFAULT NULL")
            conn.commit()
        except sqlite3.OperationalError:
            pass # Column exists

    conn.close()

# ... (init_db ends)

# ... (API routes)

@app.route('/admin/update_license', methods=['POST'])
def update_license():
    try:
        license_id = request.form.get('id')
        max_gens = request.form.get('max_generations')
        expire_str = request.form.get('expiration_date')
        
        # Collect Styles
        styles = request.form.getlist('allowed_styles') # List of strings
        styles_str = ",".join(styles) if styles else None
        
        # Fix date format
        if expire_str:
            expire_str = expire_str.replace("T", " ")
            if len(expire_str) == 16:
                expire_str += ":00"
        
        query_db('UPDATE licenses SET max_generations = ?, expiration_date = ?, allowed_styles = ? WHERE id = ?',
                 (max_gens, expire_str, styles_str, license_id), commit=True)
                 
        flash('License Updated.', 'success')
        # Return proper status code for AJAX to pick up redirect or success
        return jsonify({'status': 'success'})
    except Exception as e:
        print(f"Update Error: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/admin/delete_license/<int:license_id>', methods=['POST'])
def delete_license(license_id):
    query_db('DELETE FROM licenses WHERE id = ?', (license_id,), commit=True)
    flash('License Revoked.', 'warning')
    return redirect(url_for('admin'))

@app.route('/admin/reset_hwid/<int:license_id>', methods=['POST'])
def reset_hwid_route(license_id):
    query_db('UPDATE licenses SET hwid = NULL WHERE id = ?', (license_id,), commit=True)
    flash('HWID Reset.', 'info')
    return redirect(url_for('admin'))

if __name__ == '__main__':
    app.run(debug=True, port=5000)
