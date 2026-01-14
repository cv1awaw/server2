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
                current_generations INTEGER DEFAULT 0,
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

# Initialize DB on startup
try:
    init_db()
except Exception as e:
    print(f"DB Init Error: {e}")

# Helper to execute query with correct placeholder
def query_db(query, args=(), one=False, commit=False):
    conn = get_db_connection()
    
    if POSTGRES_URL:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        # Convert ? to %s for Postgres
        pg_query = query.replace('?', '%s')
        cur.execute(pg_query, args)
        if commit:
            conn.commit()
            rv = None
        else:
            rv = cur.fetchall()
        cur.close()
    else:
        cur = conn.cursor()
        cur.execute(query, args)
        if commit:
            conn.commit()
            rv = None
        else:
            rv = cur.fetchall()
    
    conn.close()
    return (rv[0] if rv else None) if one else rv

@app.route('/')
def index():
    return redirect(url_for('admin'))

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'create':
            note = request.form.get('note', 'Client')
            days = int(request.form.get('days', 30))
            max_gens = int(request.form.get('max_gens', 100))
            
            key_string = secrets.token_urlsafe(16)
            exp_date = datetime.datetime.now() + datetime.timedelta(days=days)
            try:
                query_db('INSERT INTO licenses (note, key_string, expiration_date, max_generations) VALUES (?, ?, ?, ?)',
                             (note, key_string, exp_date, max_gens), commit=True)
                flash(f'Created key: {key_string}', 'success')
                return redirect(url_for('admin'))
            except Exception as e:
                flash(f'Error creating key: {e}', 'error')
                return redirect(url_for('admin'))
        
        # Legacy handlers (kept for safety, though now moved to new routes)
        elif action == 'reset_hwid':
             pass # Use new route
             return redirect(url_for('admin'))
             
        elif action == 'delete':
             pass # Use new route
             return redirect(url_for('admin'))

    licenses = query_db('SELECT * FROM licenses ORDER BY id DESC')
    return render_template('admin.html', licenses=licenses)

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    if not data:
        return jsonify({'error': 'Invalid request'}), 400
    
    key_input = data.get('key')
    hwid_input = data.get('hwid')
    version_input = data.get('version')
    
    # VERSION CHECK
    REQUIRED_VERSION = "2.0"
    if version_input != REQUIRED_VERSION:
        return jsonify({'error': 'UPDATE REQUIRED: This version is outdated.\nPlease contact @iwanna2die on Telegram for the new version.'}), 403
    
    if not all([key_input, hwid_input]):
        return jsonify({'error': 'Missing key or HWID'}), 400
        
    # Find user by KEY
    user = query_db('SELECT * FROM licenses WHERE key_string = ?', (key_input,), one=True)
    
    if not user:
        return jsonify({'error': 'Invalid key'}), 401
        
    if not user['is_active']:
        return jsonify({'error': 'Key suspended'}), 403
        
    # Check Expiration
    exp_date = user['expiration_date']
    if isinstance(exp_date, str):
        try:
            exp_date = datetime.datetime.strptime(exp_date, '%Y-%m-%d %H:%M:%S.%f')
        except:
             exp_date = datetime.datetime.strptime(exp_date, '%Y-%m-%d %H:%M:%S')

    if datetime.datetime.now() > exp_date:
        return jsonify({'error': 'License expired'}), 403
        
    # HWID Logic
    current_hwid = user['hwid']
    if current_hwid is None or current_hwid == "":
        query_db('UPDATE licenses SET hwid = ? WHERE id = ?', (hwid_input, user['id']), commit=True)
        return jsonify({
            'status': 'success', 
            'message': 'License Activated. Locked to this PC.',
            'allowed_styles': user['allowed_styles']
        })
    
    elif current_hwid == hwid_input:
        return jsonify({
            'status': 'success', 
            'message': 'Login successful',
            'allowed_styles': user['allowed_styles']
        })
    else:
        return jsonify({'error': 'Key is already used on another PC.'}), 403

@app.route('/api/log_generation', methods=['POST'])
def log_generation():
    data = request.json
    key_input = data.get('key')
    hwid_input = data.get('hwid')

    user = query_db('SELECT * FROM licenses WHERE key_string = ?', (key_input,), one=True)
    
    if not user:
        return jsonify({'error': 'Invalid key'}), 401
    
    # Verify HWID again to prevent sharing key
    if user['hwid'] != hwid_input:
        return jsonify({'error': 'Invalid HWID'}), 403

    # Check Quota
    cur = user['current_generations'] or 0
    maxn = user['max_generations'] or 0
    
    if cur >= maxn:
        return jsonify({'error': 'Generation Limit Reached! Contact Admin.'}), 403
        
    # Increment
    query_db('UPDATE licenses SET current_generations = ? WHERE id = ?', (cur + 1, user['id']), commit=True)
    
    return jsonify({'status': 'success', 'remaining': maxn - (cur + 1)})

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
