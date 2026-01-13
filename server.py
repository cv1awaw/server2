import os
import sqlite3
import datetime
import uuid
import secrets
from flask import Flask, request, jsonify, render_template, redirect, url_for, flash

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)

DB_PATH = os.path.join(os.path.dirname(__file__), 'licenses.db')

# Cloud/Vercel Fix: Check if we can write to the directory. If not, use /tmp.
try:
    # Try to verify write access
    test_path = os.path.join(os.path.dirname(__file__), '.write_check')
    with open(test_path, 'w') as f:
        f.write('check')
    os.remove(test_path)
except OSError:
    # Fallback to /tmp for Vercel/Lambda (Ephemeral!)
    DB_PATH = '/tmp/licenses.db'

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # Users/Keys table
    # note: Optional text for admin to remember who owns the key
    # key_string: The UNIQUE Login Key
    # hwid: The Hardware ID this key is locked to. NULL if unused.
    # expiration_date: When the key expires.
    # is_active: Admin ban switch.
    c.execute('''
        CREATE TABLE IF NOT EXISTS licenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            note TEXT,
            key_string TEXT UNIQUE NOT NULL,
            hwid TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            expiration_date DATETIME,
            is_active BOOLEAN DEFAULT 1
        )
    ''')
    conn.commit()
    conn.close()

# Initialize DB on startup
init_db()

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

@app.route('/')
def index():
    return redirect(url_for('admin'))

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    conn = get_db_connection()
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'create':
            note = request.form.get('note', 'Client')
            days = int(request.form.get('days', 30))
            
            # Generate a secure key
            key_string = secrets.token_urlsafe(16)
            exp_date = datetime.datetime.now() + datetime.timedelta(days=days)
            try:
                conn.execute('INSERT INTO licenses (note, key_string, expiration_date) VALUES (?, ?, ?)',
                             (note, key_string, exp_date))
                conn.commit()
                flash(f'Created key: {key_string}', 'success')
            except sqlite3.IntegrityError:
                flash('Error creating key.', 'error')
        
        elif action == 'reset_hwid':
            user_id = request.form.get('user_id')
            conn.execute('UPDATE licenses SET hwid = NULL WHERE id = ?', (user_id,))
            conn.commit()
            flash('HWID Reset. Key can now be used on a new machine.', 'info')
            
        elif action == 'delete':
            user_id = request.form.get('user_id')
            conn.execute('DELETE FROM licenses WHERE id = ?', (user_id,))
            conn.commit()
            flash('Key deleted.', 'warning')

    licenses = conn.execute('SELECT * FROM licenses').fetchall()
    conn.close()
    return render_template('admin.html', licenses=licenses)

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    if not data:
        return jsonify({'error': 'Invalid request'}), 400
    
    key_input = data.get('key')
    hwid_input = data.get('hwid')
    
    if not all([key_input, hwid_input]):
        return jsonify({'error': 'Missing key or HWID'}), 400
        
    conn = get_db_connection()
    # Find user by KEY only
    user = conn.execute('SELECT * FROM licenses WHERE key_string = ?', (key_input,)).fetchone()
    conn.close()
    
    if not user:
        return jsonify({'error': 'Invalid key'}), 401
        
    if not user['is_active']:
        return jsonify({'error': 'Key suspended'}), 403
        
    # Check Expiration
    exp_date = datetime.datetime.strptime(user['expiration_date'], '%Y-%m-%d %H:%M:%S.%f')
    if datetime.datetime.now() > exp_date:
        return jsonify({'error': 'License expired'}), 403
        
    # HWID Logic
    current_hwid = user['hwid']
    if current_hwid is None or current_hwid == "":
        # Bind this HWID to the user
        conn = get_db_connection()
        conn.execute('UPDATE licenses SET hwid = ? WHERE id = ?', (hwid_input, user['id']))
        conn.commit()
        conn.close()
        return jsonify({'status': 'success', 'message': 'License Activated. Locked to this PC.'})
    
    elif current_hwid == hwid_input:
        return jsonify({'status': 'success', 'message': 'Login successful'})
    else:
        return jsonify({'error': 'Key is already used on another PC.'}), 403

if __name__ == '__main__':
    app.run(debug=True, port=5000)
