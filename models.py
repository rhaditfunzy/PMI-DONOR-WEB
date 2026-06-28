import uuid
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    role = db.Column(db.String(20), nullable=False, default='peserta') # 'admin' atau 'peserta'
    nama_lengkap = db.Column(db.String(100), nullable=False)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relations
    donor_forms = db.relationship('DonorForm', backref='user', cascade='all, delete-orphan', lazy=True)
    audit_logs = db.relationship('AuditLog', backref='user', cascade='all, delete-orphan', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method='scrypt')

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Event(db.Model):
    __tablename__ = 'events'
    id = db.Column(db.Integer, primary_key=True)
    nama_event = db.Column(db.String(150), nullable=False)
    lokasi = db.Column(db.String(150), nullable=False)
    tanggal = db.Column(db.Date, nullable=False)
    deskripsi = db.Column(db.Text, nullable=True)
    penanggung_jawab = db.Column(db.String(100), nullable=False)
    # FITUR BARU: Mengontrol akses pendaftaran via status, bukan tanggal
    status_pendaftaran = db.Column(db.String(20), nullable=False, default='Buka') # 'Buka' atau 'Tutup'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relations
    donor_forms = db.relationship('DonorForm', backref='event', cascade='all, delete-orphan', lazy=True)

class DonorForm(db.Model):
    __tablename__ = 'donor_forms'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    event_id = db.Column(db.Integer, db.ForeignKey('events.id', ondelete='CASCADE'), nullable=False)
    
    # Form Data
    umur = db.Column(db.Integer, nullable=False)
    jenis_kelamin = db.Column(db.String(15), nullable=False)
    golongan_darah = db.Column(db.String(5), nullable=False)
    rhesus = db.Column(db.String(1), nullable=False)
    nomor_hp = db.Column(db.String(20), nullable=False)
    alamat = db.Column(db.Text, nullable=True)
    jumlah_donor_sebelumnya = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relations (1-to-1 components)
    screening = db.relationship('Screening', backref='donor_form', uselist=False, cascade='all, delete-orphan')
    examination = db.relationship('Examination', backref='donor_form', uselist=False, cascade='all, delete-orphan')
    status_history = db.relationship('DonorStatus', backref='donor_form', cascade='all, delete-orphan', lazy=True)
    qr_token = db.relationship('QRToken', backref='donor_form', uselist=False, cascade='all, delete-orphan')

    @property
    def current_status(self):
        latest = DonorStatus.query.filter_by(donor_form_id=self.id).order_by(DonorStatus.timestamp.desc()).first()
        return latest.status if latest else "Menunggu Pemeriksaan"

    @property
    def blood_type(self):
        return f"{self.golongan_darah}{self.rhesus}"

class Screening(db.Model):
    __tablename__ = 'screenings'
    id = db.Column(db.Integer, primary_key=True)
    donor_form_id = db.Column(db.Integer, db.ForeignKey('donor_forms.id', ondelete='CASCADE'), nullable=False)
    
    sakit = db.Column(db.String(5), nullable=False)
    demam = db.Column(db.String(5), nullable=False)
    obat = db.Column(db.String(5), nullable=False)
    operasi = db.Column(db.String(5), nullable=False)
    tidur = db.Column(db.String(5), nullable=False)
    berat_minimal = db.Column(db.String(5), nullable=False)
    transfusi = db.Column(db.String(5), nullable=False)
    hamil = db.Column(db.String(5), nullable=True)

class Examination(db.Model):
    __tablename__ = 'examinations'
    id = db.Column(db.Integer, primary_key=True)
    donor_form_id = db.Column(db.Integer, db.ForeignKey('donor_forms.id', ondelete='CASCADE'), nullable=False)
    
    sistolik = db.Column(db.Integer, nullable=True)
    diastolik = db.Column(db.Integer, nullable=True)
    hemoglobin = db.Column(db.Float, nullable=True)
    berat_badan = db.Column(db.Float, nullable=True)
    suhu_tubuh = db.Column(db.Float, nullable=True)
    catatan_petugas = db.Column(db.Text, nullable=True)
    petugas_id = db.Column(db.Integer, db.ForeignKey('users.id'))

class DonorStatus(db.Model):
    __tablename__ = 'donor_status'
    id = db.Column(db.Integer, primary_key=True)
    donor_form_id = db.Column(db.Integer, db.ForeignKey('donor_forms.id', ondelete='CASCADE'), nullable=False)
    status = db.Column(db.String(30), nullable=False, default='Menunggu Pemeriksaan')
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

class QRToken(db.Model):
    __tablename__ = 'qr_tokens'
    id = db.Column(db.Integer, primary_key=True)
    donor_form_id = db.Column(db.Integer, db.ForeignKey('donor_forms.id', ondelete='CASCADE'), nullable=False)
    token = db.Column(db.String(64), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class AuditLog(db.Model):
    __tablename__ = 'audit_logs'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=True)
    jenis_aksi = db.Column(db.String(100), nullable=False)
    detail_perubahan = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)