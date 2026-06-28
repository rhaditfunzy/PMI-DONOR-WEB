import io
import os
import re
import secrets
import sqlite3
from datetime import datetime
from flask import Flask, render_template, redirect, url_for, flash, request, send_file, abort, session
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
import qrcode
import openpyxl
from openpyxl.styles import Font, PatternFill

from models import db, User, Event, DonorForm, Screening, Examination, DonorStatus, QRToken, AuditLog

# Optional environment loading for local deployment convenience
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

app = Flask(__name__)
secret_key = os.environ.get('SECRET_KEY')
if not secret_key:
    secret_key = secrets.token_hex(32)
    if os.environ.get('FLASK_ENV', '').lower() != 'development':
        print('[WARNING] SECRET_KEY environment variable is not set. Using a random key for this run.')

app.config['SECRET_KEY'] = secret_key
base_dir = os.path.abspath(os.path.dirname(__file__))
old_db = os.path.join(base_dir, 'instance', 'pmi_donor.db')
debug_mode = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
use_secure_cookie = os.environ.get('SESSION_COOKIE_SECURE', 'false').lower() == 'true'

selected_db = 'sqlite:///' + old_db.replace('\\', '/')

app.config['SQLALCHEMY_DATABASE_URI'] = selected_db
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SESSION_COOKIE_SECURE'] = use_secure_cookie and not debug_mode
app.config['REMEMBER_COOKIE_SECURE'] = use_secure_cookie and not debug_mode
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['REMEMBER_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['REMEMBER_COOKIE_SAMESITE'] = 'Lax'

# Ensure old DB schema has rhesus column on startup
try:
    conn = sqlite3.connect(old_db)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info('donor_forms')")
    columns = [row[1] for row in cur.fetchall()]
    if 'rhesus' not in columns:
        cur.execute('ALTER TABLE donor_forms ADD COLUMN rhesus VARCHAR(1) DEFAULT "+"')
        cur.execute('UPDATE donor_forms SET rhesus = "+" WHERE rhesus IS NULL')
        conn.commit()
    conn.close()
except Exception as err:
    print(f'[WARNING] Tidak dapat memperbarui schema pmi_donor.db: {err}')

@app.context_processor
def csrf_context_processor():
    return dict(csrf_token=generate_csrf_token)

@app.before_request
def csrf_protect():
    if request.method == 'POST':
        token = request.form.get('_csrf_token')
        if not token or token != session.get('_csrf_token'):
            abort(400, description='CSRF token invalid or missing.')

db.init_app(app)

login_manager = LoginManager()
login_manager.login_view = 'login_peserta'
login_manager.init_app(app)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- VALIDATOR FINITE STATE MACHINE (FSM) ---
VALID_TRANSITIONS = {
    'Menunggu Pemeriksaan': ['Lolos Donor', 'Tidak Lolos'],
    'Lolos Donor': ['Hadiah Sudah Diambil'],  # LANGSUNG LOMPAT KE HADIAH
    'Tidak Lolos': [],
    'Hadiah Sudah Diambil': []
}

def change_donor_status(donor_form, next_status, actor_id, detail_msg=""):
    current = donor_form.current_status
    if next_status not in VALID_TRANSITIONS.get(current, []):
        return False, f"Transisi status dari '{current}' ke '{next_status}' tidak valid!"

    new_status = DonorStatus(donor_form_id=donor_form.id, status=next_status)
    db.session.add(new_status)

    log = AuditLog(
        user_id=actor_id,
        jenis_aksi="Perubahan Status Donor",
        detail_perubahan=f"Mengubah status Formulir ID {donor_form.id} dari '{current}' -> '{next_status}'. {detail_msg}"
    )
    db.session.add(log)
    db.session.commit()
    return True, "Status berhasil diperbarui."

# --- UTILITY ---

def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def generate_csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


# --- AUTO SEEDER AKUN ADMIN ---
def seed_admin():
    admin_username = os.environ.get('DEFAULT_ADMIN_USERNAME')
    admin_password = os.environ.get('DEFAULT_ADMIN_PASSWORD')
    if not admin_username or not admin_password:
        print('[INFO] DEFAULT_ADMIN_USERNAME or DEFAULT_ADMIN_PASSWORD not set. Default admin user not created.')
        return

    admin = User.query.filter_by(username=admin_username, role='admin').first()
    if not admin:
        new_admin = User(role='admin', nama_lengkap='Admin PMI Batola', username=admin_username)
        new_admin.set_password(admin_password)
        db.session.add(new_admin)
        db.session.commit()
        print('[Sistem] Akun Admin otomatis berhasil dibuat.')

# --- UTILITY GENERATE UNIQUE USERNAME ---
def generate_unique_username(nama_lengkap):
    clean_name = "".join(x for x in nama_lengkap.title() if x.isalnum())
    while True:
        suffix = "".join(secrets.choice("ABCDEFGHIJKLMNPQRSTUVWXYZ123456789") for _ in range(4))
        username = f"{clean_name}_{suffix}"
        if not User.query.filter_by(username=username).first():
            return username

# --- ROUTES: AUTHENTICATION ---

@app.route('/', methods=['GET', 'POST'])
def login_peserta():
    if current_user.is_authenticated:
        return redirect(url_for('admin_dashboard' if current_user.role == 'admin' else 'peserta_dashboard'))

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        user = User.query.filter_by(username=username, role='peserta').first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for('peserta_dashboard'))
        flash('Username (USN) atau Password salah!', 'danger')
    return render_template('index.html')

@app.route('/admin/login', methods=['GET', 'POST'])
def login_admin():
    if current_user.is_authenticated and current_user.role == 'admin':
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        user = User.query.filter_by(username=username, role='admin').first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for('admin_dashboard'))
        flash('Kredensial Admin salah!', 'danger')
    return render_template('login_admin.html')

@app.route('/register', methods=['GET', 'POST'])
def register_peserta():
    if request.method == 'POST':
        nama_lengkap = request.form.get('nama_lengkap')
        password = request.form.get('password')

        if not nama_lengkap or not password:
            flash('Semua field wajib diisi!', 'danger')
            return redirect(url_for('register_peserta'))

        if len(password) < 6:
            flash('Kata sandi minimal harus 6 karakter.', 'danger')
            return redirect(url_for('register_peserta'))

        username = generate_unique_username(nama_lengkap)
        new_user = User(role='peserta', nama_lengkap=nama_lengkap, username=username)
        new_user.set_password(password)

        db.session.add(new_user)
        db.session.commit()

        flash(
            f'🎉 Registrasi Berhasil! CATAT BAIK-BAIK USERNAME (USN) ANDA: 👉 {username} 👈 '
            f'Ingat! Anda WAJIB login menggunakan Username tersebut, BUKAN menggunakan Nama Lengkap Anda.',
            'success'
        )
        return redirect(url_for('login_peserta'))
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login_peserta'))

# --- ROUTES: PESERTA ---

@app.route('/peserta/dashboard')
@login_required
def peserta_dashboard():
    if current_user.role != 'peserta': return redirect(url_for('login_admin'))

    forms = DonorForm.query.filter_by(user_id=current_user.id).order_by(DonorForm.created_at.desc()).all()
    total_donor = sum(1 for f in forms if f.current_status in ['Hadiah Sudah Diambil'])
    available_events = Event.query.filter_by(status_pendaftaran='Buka').all()

    return render_template('peserta_dashboard.html', forms=forms, total_donor=total_donor, events=available_events)

@app.route('/peserta/daftar-donor/<int:event_id>', methods=['GET', 'POST'])
@login_required
def form_donor(event_id):
    if current_user.role != 'peserta': return redirect(url_for('login_admin'))
    event = Event.query.get_or_404(event_id)

    if event.status_pendaftaran != 'Buka':
        flash('Pendaftaran untuk event ini telah ditutup oleh admin!', 'danger')
        return redirect(url_for('peserta_dashboard'))

    existing = DonorForm.query.filter_by(user_id=current_user.id, event_id=event.id).all()
    for e in existing:
        if e.current_status not in ['Tidak Lolos', 'Hadiah Sudah Diambil']:
            flash('Anda memiliki pendaftaran aktif yang sedang diproses pada event ini!', 'warning')
            return redirect(url_for('peserta_dashboard'))

    if request.method == 'POST':
        nama_lengkap = current_user.nama_lengkap
        nomor_hp = request.form.get('nomor_hp')
        jenis_kelamin = request.form.get('jenis_kelamin')
        golongan_darah = request.form.get('golongan_darah')
        rhesus = request.form.get('rhesus')
        umur = safe_int(request.form.get('umur'), None)
        jumlah_donor_sebelumnya = safe_int(request.form.get('jumlah_donor_sebelumnya', 0), 0)

        if umur is None or umur < 17 or umur > 65:
            flash('Umur harus diisi antara 17 hingga 65 tahun.', 'danger')
            return redirect(url_for('form_donor', event_id=event_id))

        if jenis_kelamin not in ['Laki-laki', 'Perempuan']:
            flash('Jenis kelamin tidak valid.', 'danger')
            return redirect(url_for('form_donor', event_id=event_id))

        if golongan_darah not in ['A', 'B', 'AB', 'O']:
            flash('Golongan darah tidak valid.', 'danger')
            return redirect(url_for('form_donor', event_id=event_id))

        if rhesus not in ['+', '-']:
            flash('Rhesus darah tidak valid.', 'danger')
            return redirect(url_for('form_donor', event_id=event_id))

        if not nomor_hp or len(nomor_hp) < 8:
            flash('Nomor HP harus diisi dengan benar.', 'danger')
            return redirect(url_for('form_donor', event_id=event_id))

        form_data = DonorForm(
            user_id=current_user.id,
            event_id=event.id,
            umur=umur,
            jenis_kelamin=jenis_kelamin,
            golongan_darah=golongan_darah,
            rhesus=rhesus,
            nomor_hp=nomor_hp,
            alamat=request.form.get('alamat'),
            jumlah_donor_sebelumnya=jumlah_donor_sebelumnya
        )
        db.session.add(form_data)
        db.session.flush()

        screening_data = Screening(
            donor_form_id=form_data.id,
            sakit=request.form.get('sakit'),
            demam=request.form.get('demam'),
            obat=request.form.get('obat'),
            operasi=request.form.get('operasi'),
            tidur=request.form.get('tidur'),
            berat_minimal=request.form.get('berat_minimal'),
            transfusi=request.form.get('transfusi'),
            hamil=request.form.get('hamil') if jenis_kelamin == 'Perempuan' else 'Tidak'
        )
        db.session.add(screening_data)

        init_status = DonorStatus(donor_form_id=form_data.id, status='Menunggu Pemeriksaan')
        db.session.add(init_status)

        qr_token = QRToken(donor_form_id=form_data.id)
        db.session.add(qr_token)

        db.session.commit()
        flash('Pendaftaran donor berhasil! QR Code Anda siap digunakan.', 'success')
        return redirect(url_for('view_qr', form_id=form_data.id))

    return render_template('peserta_form.html', event=event)

@app.route('/peserta/qr/<int:form_id>')
@login_required
def view_qr(form_id):
    form = DonorForm.query.get_or_404(form_id)
    if form.user_id != current_user.id and current_user.role != 'admin':
        return "Akses Ditolak", 403
    return render_template('peserta_form.html', view_qr=True, form=form)

@app.route('/qr/generate/<token>')
def generate_qr_image(token):
    qr_rec = QRToken.query.filter_by(token=token).first_or_404()
    verify_url = request.url_root.rstrip('/') + url_for('verify_qr_token', token=token)

    qr = qrcode.QRCode(version=1, box_size=10, border=4)
    qr.add_data(verify_url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#DC2626", back_color="white")
    img_io = io.BytesIO()
    img.save(img_io, 'PNG')
    img_io.seek(0)
    return send_file(img_io, mimetype='image/png')

# --- ROUTES: ADMIN (MANAGEMENT & DASHBOARD) ---

@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))

    total_peserta = User.query.filter_by(role='peserta').count()
    total_event = Event.query.count()

    forms = DonorForm.query.all()
    stats = {
        'Menunggu Pemeriksaan': 0, 'Lolos Donor': 0, 'Tidak Lolos': 0, 'Hadiah Sudah Diambil': 0
    }
    for f in forms:
        if f.current_status in stats:
            stats[f.current_status] += 1

    return render_template('admin_dashboard.html', total_peserta=total_peserta, total_event=total_event, stats=stats)

# --- ROUTE DETAIL LOG HADIAH BARU (DATABASE REALTIME) ---
@app.route('/admin/hadiah')
@login_required
def admin_hadiah():
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))

    # Mencari seluruh formulir donor yang berstatus 'Hadiah Sudah Diambil'
    forms = DonorForm.query.all()
    peserta_hadiah = [f for f in forms if f.current_status == 'Hadiah Sudah Diambil']

    return render_template('admin_hadiah.html', peserta=peserta_hadiah)

@app.route('/admin/events', methods=['GET', 'POST'])
@login_required
def admin_events():
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))
    if request.method == 'POST':
        nama_event = request.form.get('nama_event')
        lokasi = request.form.get('lokasi')
        tanggal_input = request.form.get('tanggal')
        penanggung_jawab = request.form.get('penanggung_jawab')

        if not nama_event or not lokasi or not tanggal_input or not penanggung_jawab:
            flash('Nama event, lokasi, tanggal, dan penanggung jawab wajib diisi.', 'danger')
            return redirect(url_for('admin_events'))

        try:
            tanggal = datetime.strptime(tanggal_input, '%Y-%m-%d').date()
        except ValueError:
            flash('Format tanggal event tidak valid.', 'danger')
            return redirect(url_for('admin_events'))

        new_event = Event(
            nama_event=nama_event,
            lokasi=lokasi,
            tanggal=tanggal,
            deskripsi=request.form.get('deskripsi'),
            penanggung_jawab=penanggung_jawab,
            status_pendaftaran='Buka'
        )
        db.session.add(new_event)

        log = AuditLog(user_id=current_user.id, jenis_aksi="Tambah Event", detail_perubahan=f"Membuat Event Baru: {new_event.nama_event}")
        db.session.add(log)
        db.session.commit()
        flash('Event baru berhasil ditambahkan!', 'success')
        return redirect(url_for('admin_events'))

    events = Event.query.order_by(Event.tanggal.desc()).all()
    return render_template('admin_events.html', events=events)

@app.route('/admin/event/toggle/<int:event_id>', methods=['POST'])
@login_required
def toggle_event_status(event_id):
    if current_user.role != 'admin':
        return redirect(url_for('login_peserta'))

    event = Event.query.get_or_404(event_id)

    if event.status_pendaftaran == 'Buka':
        event.status_pendaftaran = 'Tutup'
        msg = f"Pendaftaran untuk event '{event.nama_event}' telah DITUTUP."
    else:
        event.status_pendaftaran = 'Buka'
        msg = f"Pendaftaran untuk event '{event.nama_event}' telah DIBUKA."

    log = AuditLog(user_id=current_user.id, jenis_aksi="Ubah Status Pendaftaran Event", detail_perubahan=msg)
    db.session.add(log)
    db.session.commit()
    flash(msg, 'success')
    return redirect(url_for('admin_events'))

@app.route('/admin/event/delete/<int:event_id>', methods=['POST'])
@login_required
def delete_event(event_id):
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))
    event = Event.query.get_or_404(event_id)

    has_pendaftar = DonorForm.query.filter_by(event_id=event.id).first()
    if has_pendaftar:
        flash(f"Gagal menghapus! Event '{event.nama_event}' sudah memiliki log pendaftar aktif.", 'danger')
        return redirect(url_for('admin_events'))

    nama_event = event.nama_event
    db.session.delete(event)

    log = AuditLog(user_id=current_user.id, jenis_aksi="Hapus Event", detail_perubahan=f"Menghapus Event: {nama_event}")
    db.session.add(log)
    db.session.commit()

    flash(f"Event '{nama_event}' berhasil dihapus!", 'success')
    return redirect(url_for('admin_events'))

@app.route('/admin/users', methods=['GET'])
@login_required
def admin_users():
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))
    search_q = request.args.get('q', '')

    query = db.session.query(User).filter(User.role == 'peserta')\
        .outerjoin(DonorForm, User.id == DonorForm.user_id)\
        .outerjoin(Event, DonorForm.event_id == Event.id)

    if search_q:
        query = query.filter(
            (User.nama_lengkap.like(f"%{search_q}%")) |
            (User.username.like(f"%{search_q}%")) |
            (DonorForm.nomor_hp.like(f"%{search_q}%")) |
            (Event.nama_event.like(f"%{search_q}%"))
        )

    results = query.group_by(User.id).order_by(Event.tanggal.desc(), User.created_at.desc()).all()
    return render_template('admin_users.html', results=results, search_q=search_q)

@app.route('/admin/user/delete/<int:user_id>', methods=['POST'])
@login_required
def delete_user(user_id):
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))
    user = User.query.get_or_404(user_id)

    if user.role == 'admin':
        flash("Sistem proteksi menolak penghapusan sesama akun Admin!", "danger")
        return redirect(url_for('admin_users'))

    donor_forms = DonorForm.query.filter_by(user_id=user.id).all()
    for form in donor_forms:
        Screening.query.filter_by(donor_form_id=form.id).delete()
        Examination.query.filter_by(donor_form_id=form.id).delete()
        QRToken.query.filter_by(donor_form_id=form.id).delete()
        DonorStatus.query.filter_by(donor_form_id=form.id).delete()
        db.session.delete(form)

    nama_user = user.nama_lengkap
    db.session.delete(user)

    log = AuditLog(user_id=current_user.id, jenis_aksi="Hapus User", detail_perubahan=f"Menghapus Akun Peserta: {nama_user} ({user.username})")
    db.session.add(log)
    db.session.commit()

    flash(f"Akun peserta '{nama_user}' dan seluruh arsip datanya sukses dimusnahkan!", 'success')
    return redirect(url_for('admin_users'))

# --- ROUTES: SCAN QR & VETTING WORKFLOW ---

@app.route('/admin/scan', methods=['GET', 'POST'])
@login_required
def admin_scan_input():
    if current_user.role != 'admin':
        return redirect(url_for('login_peserta'))
    if request.method == 'POST':
        token = request.form.get('token')
        if "/verify/" in token:
            token = token.split("/verify/")[-1]
        return redirect(url_for('verify_qr_token', token=token))
    return render_template('admin_scan.html')


@app.route('/verify/<token>', methods=['GET', 'POST'])
@login_required
def verify_qr_token(token):
    if current_user.role != 'admin':
        return "Akses Khusus Petugas", 403

    qr_rec = QRToken.query.filter_by(token=token).first_or_404()
    form = qr_rec.donor_form

    if request.method == 'POST':
        action = request.form.get('action')

        if action in ['Lolos Donor', 'Tidak Lolos']:
            exam = Examination.query.filter_by(donor_form_id=form.id).first()
            if not exam:
                exam = Examination(donor_form_id=form.id)
                db.session.add(exam)
            exam.sistolik = safe_int(request.form.get('sistolik', 0), 0)
            exam.diastolik = safe_int(request.form.get('diastolik', 0), 0)
            exam.hemoglobin = safe_float(request.form.get('hemoglobin', 0), 0.0)
            exam.berat_badan = safe_float(request.form.get('berat_badan', 0), 0.0)
            exam.suhu_tubuh = safe_float(request.form.get('suhu_tubuh', 0), 0.0)
            exam.catatan_petugas = request.form.get('catatan_petugas')
            exam.petugas_id = current_user.id
            db.session.commit()

        success, msg = change_donor_status(form, action, current_user.id)
        if success:
            flash(f"Status diperbarui menjadi: {action}", 'success')
        else:
            flash(msg, 'danger')
        return redirect(url_for('verify_qr_token', token=token))

    exam = Examination.query.filter_by(donor_form_id=form.id).first()
    return render_template('admin_scan.html', form=form, exam=exam, token=token)

# --- ROUTES: EXPORT DATA ---

@app.route('/admin/export/<fmt>')
@login_required
def export_data(fmt):
    if current_user.role != 'admin': return redirect(url_for('login_peserta'))
    event_id = request.args.get('event_id')

    query = DonorForm.query
    if event_id:
        query = query.filter_by(event_id=event_id)
    data_list = query.all()

    if fmt == 'excel':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data Donor Darah"

        headers = ["Nama Lengkap", "Username", "Event", "Gol Darah", "Status Terakhir", "No HP", "Sistolik", "Diastolik", "Hb"]
        ws.append(headers)

        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(start_color="DC2626", end_color="DC2626", fill_type="solid")

        for f in data_list:
            ex = f.examination
            ws.append([
                f.user.nama_lengkap, f.user.username, f.event.nama_event, f.blood_type,
                f.current_status, f.nomor_hp, ex.sistolik if ex else '', ex.diastolik if ex else '', ex.hemoglobin if ex else ''
            ])

        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        return send_file(out, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=f"Donor_Export_{datetime.now().strftime('%Y%m%d')}.xlsx")

    elif fmt == 'csv':
        csv_data = "Nama Lengkap,Username,Event,Gol Darah,Status Terakhir,No HP\n"
        for f in data_list:
            csv_data += f'"{f.user.nama_lengkap}","{f.user.username}","{f.event.nama_event}","{f.blood_type}","{f.current_status}","{f.nomor_hp}"\n'

        out = io.BytesIO(csv_data.encode('utf-8'))
        return send_file(out, mimetype="text/csv", as_attachment=True, download_name=f"Donor_Export_{datetime.now().strftime('%Y%m%d')}.csv")

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        seed_admin()

    debug_mode = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
    use_secure_cookie = os.environ.get('SESSION_COOKIE_SECURE', 'false').lower() == 'true'

    app.config['SESSION_COOKIE_SECURE'] = use_secure_cookie and not debug_mode
    app.config['REMEMBER_COOKIE_SECURE'] = use_secure_cookie and not debug_mode
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['REMEMBER_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['REMEMBER_COOKIE_SAMESITE'] = 'Lax'

    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=debug_mode)