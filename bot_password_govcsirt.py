import asyncio
import base64
import csv
import html
import io
import logging
import os
import re
from datetime import date, datetime, timedelta

import mysql.connector
from Crypto.Cipher import AES
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)


VERSION = "1.2.0"


# ---------------------------------------------------------------------------
# Konfigurasi (dibaca dari environment variable / file .env)
# ---------------------------------------------------------------------------
def _load_env_file(path=".env"):
    """Memuat pasangan KEY=VALUE dari file .env bila tersedia (opsional)."""
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            env_key, env_value = line.split("=", 1)
            os.environ.setdefault(
                env_key.strip(), env_value.strip().strip('"').strip("'")
            )


def _required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            "Environment variable {} belum diatur. Lihat .env.example.".format(name)
        )
    return value


def _parse_int_set(raw_value):
    return {
        int(item.strip())
        for item in raw_value.replace(";", ",").split(",")
        if item.strip()
    }


_load_env_file()

# Production
TOKEN = _required_env("TELEGRAM_BOT_TOKEN")
DB_PASSWORD = _required_env("DB_PASSWORD")
CHANNEL_ID = int(_required_env("TELEGRAM_CHANNEL_ID"))

# Kunci AES (32 byte untuk AES-256). Mendukung string 32 karakter,
# hex 64 karakter, atau base64 44 karakter.
_key_raw = _required_env("AES_KEY")
if len(_key_raw) == 64:
    key = bytes.fromhex(_key_raw)
else:
    try:
        key = base64.b64decode(_key_raw, validate=True)
    except Exception:
        key = _key_raw.encode("utf-8")
if len(key) not in (16, 24, 32):
    raise RuntimeError("AES_KEY harus 16, 24, atau 32 byte.")

# Konfigurasi database utama (token & password notifikasi) - tidak perlu diubah skemanya
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "root")
DB_NAME = os.environ.get("DB_NAME", "sidatu")

# Konfigurasi database terpisah untuk profil/data diri Telegram.
# Bila hanya PROFILE_DB_NAME yang diisi, host/user/password mengikuti database utama.
PROFILE_DB_HOST = os.environ.get("PROFILE_DB_HOST", DB_HOST)
PROFILE_DB_PORT = int(os.environ.get("PROFILE_DB_PORT", str(DB_PORT)))
PROFILE_DB_USER = os.environ.get("PROFILE_DB_USER", DB_USER)
PROFILE_DB_PASSWORD = os.environ.get("PROFILE_DB_PASSWORD", DB_PASSWORD)
PROFILE_DB_NAME = os.environ.get("PROFILE_DB_NAME", "govcsirt_bot")

# Telegram user_id yang diizinkan mengakses panel admin
ADMIN_USER_ID = int(os.environ.get("ADMIN_USER_ID", "6158960003"))

# Pengiriman otomatis laporan log harian (database profil) ke Telegram admin.
# Periode laporan: hari sebelumnya pukul 16:00 s.d. hari ini pukul 16:00.
LOG_REPORT_CHAT_ID = int(
    os.environ.get("LOG_REPORT_CHAT_ID", str(ADMIN_USER_ID))
)
LOG_REPORT_HOUR = int(os.environ.get("LOG_REPORT_HOUR", "16"))
LOG_REPORT_MINUTE = int(os.environ.get("LOG_REPORT_MINUTE", "0"))
LOG_RETENTION_DAYS = int(os.environ.get("LOG_RETENTION_DAYS", "30"))

# Nilai kolom respon yang menandakan password notifikasi sudah diakses
RESPON_SUDAH_DIAKSES = {1, 8}

# Daftar Telegram user_id yang dikecualikan dari update status respon
EXCLUDED_USERS = _parse_int_set(os.environ.get("EXCLUDED_USERS", ""))

# Daftar id_sh yang boleh melakukan bypass update status untuk email @bssn.go.id
BSSN_BYPASS_ID_SH = _parse_int_set(
    os.environ.get("BSSN_BYPASS_ID_SH", "2476,894")
)

# Tautan kontak resmi (hotline Telegram @GovCSIRT_ID, user ID 6158960003)
CONTACT_URL = os.environ.get("CONTACT_URL", "https://t.me/GovCSIRT_ID")

# Tautan survei
SURVEY_URL = os.environ.get(
    "SURVEY_URL",
    "https://skm.go.id/share/instansi/358af1fd-d11d-454a-a2ed-3d5fdd8e84e5/2",
)

# Pesan konstan
SURVEY_MESSAGE = (
    "Dalam rangka meningkatkan kualitas layanan dan efektivitas deteksi ancaman siber, "
    "Badan Siber dan Sandi Negara (BSSN) melalui Direktorat Keamanan Informasi Vital dan "
    "Data Strategis menyelenggarakan Survei Layanan Gov-CSIRT Tahun Anggaran 2027. "
    "Survei ini dilakukan secara periodik "
    "untuk memperoleh masukan dari instansi/organisasi penerima layanan terkait tingkat "
    "kesesuaian informasi hasil deteksi anomali serta kepuasan terhadap proses penanganan, "
    "koordinasi, dan tindak lanjut melalui hotline Gov-CSIRT\n\n"
    "Silakan mengisi survei melalui tautan berikut:\n{}\n\n"
    "Partisipasi Anda sangat berarti dalam upaya perbaikan berkelanjutan dan penguatan "
    "layanan keamanan siber nasional. Seluruh data dan informasi yang diberikan akan "
    "dijaga kerahasiaannya dan digunakan semata-mata untuk kepentingan evaluasi dan "
    "pengembangan layanan.\n\n"
    "Terima kasih atas waktu dan kontribusi Anda!"
).format(SURVEY_URL)

# Pesan SKM ditampilkan tersembunyi (spoiler) hingga diketuk pengguna
SURVEY_MESSAGE_SPOILER = (
    "<tg-spoiler>" + html.escape(SURVEY_MESSAGE) + "</tg-spoiler>"
)

# Jeda sebelum riwayat chat dihapus setelah password berhasil dikirim
HISTORY_CLEANUP_DELAY_SECONDS = float(
    os.environ.get("HISTORY_CLEANUP_DELAY_SECONDS", "60")
)
_CLEANUP_DELAY_LABEL = (
    str(int(HISTORY_CLEANUP_DELAY_SECONDS))
    if HISTORY_CLEANUP_DELAY_SECONDS == int(HISTORY_CLEANUP_DELAY_SECONDS)
    else str(HISTORY_CLEANUP_DELAY_SECONDS)
)

# Sementara SKM (survei) tidak dikirim sama sekali.
# Set KIRIM_SKM=1 di environment untuk mengaktifkan kembali pengiriman SKM.
SEND_SKM = os.environ.get("KIRIM_SKM", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "ya",
)

WELCOME_TEXT = (
    "Terima kasih telah menghubungi Gov-CSIRT.\n\n"
    "Silakan pilih layanan yang Anda butuhkan:"
)

FINAL_THANKS_TEXT = (
    "Terima kasih telah menggunakan layanan Gov-CSIRT.\n\n"
    f"Riwayat chat ini akan dihapus otomatis dalam {_CLEANUP_DELAY_LABEL} detik."
)

# Konfigurasi logging untuk debugging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
# Matikan log request httpx agar URL yang memuat token bot tidak tercetak di log
logging.getLogger("httpx").setLevel(logging.WARNING)

# Inisialisasi status data user
user_data_status = {}
user_data_cache = {}
user_data_step = {}
user_question_message_ids = {}
user_history_message_ids = {}
user_attempts = {}

# Urutan pertanyaan data diri dan teks pertanyaannya
DATA_FLOW = ["nama", "nama_csirt", "instansi", "hp", "email"]
FIELD_QUESTIONS = {
    "nama": "Silakan tulis nama lengkap Anda:",
    "nama_csirt": "Silakan tulis nama CSIRT Anda:",
    "instansi": "Silakan tulis asal instansi Anda:",
    "hp": "Silakan tulis nomor HP Anda (contoh: 081234567890):",
    "email": "Silakan tulis email Anda:",
}


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
def _validated_db_name(db_name):
    """Memastikan nama database hanya berisi karakter aman untuk identifier."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", db_name or ""):
        raise RuntimeError(
            "Nama database tidak valid (hanya huruf, angka, underscore): {}".format(
                db_name
            )
        )
    return db_name


def _is_unknown_database_error(err):
    errno = getattr(err, "errno", None)
    pesan = str(err).lower()
    return errno == 1049 or "unknown database" in pesan or "1049" in pesan


def _connect_with_autocreate(host, port, user, password, db_name):
    """Konek ke database; bila database belum ada, buat otomatis lalu konek ulang."""
    try:
        return mysql.connector.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=db_name,
            autocommit=True,
        )
    except mysql.connector.Error as err:
        if not _is_unknown_database_error(err):
            raise
        logging.warning(
            "Database '{}' belum ada; mencoba membuat otomatis...".format(db_name)
        )

    safe_name = _validated_db_name(db_name)
    admin_connection = mysql.connector.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        autocommit=True,
    )
    try:
        cursor = admin_connection.cursor()
        try:
            cursor.execute(
                "CREATE DATABASE IF NOT EXISTS `{}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci".format(
                    safe_name
                )
            )
        finally:
            cursor.close()
    finally:
        admin_connection.close()

    return mysql.connector.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=db_name,
        autocommit=True,
    )


def _ensure_profile_table(connection):
    """Membuat tabel profil Telegram di database terpisah bila belum ada."""
    cursor = connection.cursor()
    try:
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS telegram_user_profiles ("
            "telegram_user_id BIGINT PRIMARY KEY, "
            "nama VARCHAR(255), "
            "nama_csirt VARCHAR(255), "
            "instansi VARCHAR(255), "
            "hp VARCHAR(50), "
            "email VARCHAR(255), "
            "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
            "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS log_permintaan ("
            "id BIGINT AUTO_INCREMENT PRIMARY KEY, "
            "waktu DATETIME NOT NULL, "
            "telegram_user_id BIGINT NULL, "
            "nama VARCHAR(255), "
            "nama_csirt VARCHAR(255), "
            "instansi VARCHAR(255), "
            "email VARCHAR(255), "
            "no_notif VARCHAR(100), "
            "jenis_notifikasi VARCHAR(100), "
            "respon_awal INT NULL, "
            "respon_akhir INT NULL, "
            "keterangan TEXT, "
            "INDEX idx_log_permintaan_waktu (waktu), "
            "INDEX idx_log_permintaan_notif (no_notif)"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
        connection.commit()
    except mysql.connector.Error as err:
        logging.warning("Gagal memastikan tabel profil: {}".format(err))
    finally:
        cursor.close()


def connect_to_db():
    """Konek ke database utama (sidatu). Database/tabel TIDAK dibuat otomatis."""
    try:
        return mysql.connector.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            autocommit=True,
        )
    except mysql.connector.Error as err:
        logging.error("Database connection error: {}".format(err))
        exit(1)


def connect_profile_db():
    try:
        connection = _connect_with_autocreate(
            PROFILE_DB_HOST,
            PROFILE_DB_PORT,
            PROFILE_DB_USER,
            PROFILE_DB_PASSWORD,
            PROFILE_DB_NAME,
        )
    except mysql.connector.Error as err:
        logging.error("Profile database connection error: {}".format(err))
        exit(1)
    _ensure_profile_table(connection)
    return connection


# Inisialisasi koneksi database utama dan database profil terpisah.
# Database utama (sidatu) wajib sudah ada dan tidak diubah otomatis.
# Database profil + tabel telegram_user_profiles dibuat otomatis bila belum ada.
db = connect_to_db()
profile_db = connect_profile_db()


def check_and_reconnect_db():
    global db
    try:
        if db is None or not db.is_connected():
            logging.warning("Reconnecting to the database...")
            db = connect_to_db()
    except mysql.connector.Error as err:
        logging.error("Error during database reconnection: {}".format(err))
        db = connect_to_db()


def check_and_reconnect_profile_db():
    global profile_db
    try:
        if profile_db is None or not profile_db.is_connected():
            logging.warning("Reconnecting to the profile database...")
            profile_db = connect_profile_db()
    except mysql.connector.Error as err:
        logging.error(
            "Error during profile database reconnection: {}".format(err)
        )
        profile_db = connect_profile_db()


def get_user_profile(user_id):
    """Mengambil data diri yang tersimpan untuk telegram_user_id."""
    check_and_reconnect_profile_db()
    cursor = profile_db.cursor()
    try:
        cursor.execute(
            "SELECT nama, nama_csirt, instansi, hp, email "
            "FROM telegram_user_profiles WHERE telegram_user_id = %s",
            (user_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        return {
            "nama": row[0],
            "nama_csirt": row[1],
            "instansi": row[2],
            "hp": row[3],
            "email": row[4],
        }
    except mysql.connector.Error as err:
        logging.error("Database error saat mengambil profil: {}".format(err))
        return None
    finally:
        cursor.close()


def save_user_profile(user_id, user_data):
    """Menyimpan/memperbarui data diri yang terikat ke telegram_user_id."""
    check_and_reconnect_profile_db()
    cursor = profile_db.cursor()
    try:
        cursor.execute(
            "INSERT INTO telegram_user_profiles "
            "(telegram_user_id, nama, nama_csirt, instansi, hp, email) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE "
            "nama=VALUES(nama), nama_csirt=VALUES(nama_csirt), "
            "instansi=VALUES(instansi), hp=VALUES(hp), email=VALUES(email)",
            (
                user_id,
                user_data.get("nama", ""),
                user_data.get("nama_csirt", ""),
                user_data.get("instansi", ""),
                user_data.get("hp", ""),
                user_data.get("email", ""),
            ),
        )
        profile_db.commit()
    except mysql.connector.Error as err:
        logging.error("Database error saat menyimpan profil: {}".format(err))
    finally:
        cursor.close()


# ---------------------------------------------------------------------------
# Data & analitik panel admin
# ---------------------------------------------------------------------------
AKSESLOG_PATTERN = re.compile(
    r"^ubah status no_notif:\s*(.+?)(?:\s+\(telegram user_id:\s*(\d+)\))?$"
)


def parse_akseslog(keterangan):
    """Mengambil (no_notif, telegram_user_id) dari kolom keterangan akseslog."""
    match = AKSESLOG_PATTERN.match((keterangan or "").strip())
    if not match:
        return None, None
    user_id = int(match.group(2)) if match.group(2) else None
    return match.group(1).strip(), user_id


def _nilai_tanggal(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.strptime(value[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def _format_keterangan_log(no_notif, telegram_user_id):
    return "akses password notifikasi: {} (telegram user_id: {})".format(
        no_notif or "-", telegram_user_id or "-"
    )


def catat_log_permintaan(
    user_id,
    user_data,
    no_notif,
    jenis_notif,
    respon_awal,
    respon_akhir,
    keterangan,
    waktu=None,
):
    """Menyimpan log permintaan password ke database profil (dipakai panel admin)."""
    check_and_reconnect_profile_db()
    waktu = waktu or datetime.now()
    cursor = profile_db.cursor()
    try:
        cursor.execute(
            "INSERT INTO log_permintaan "
            "(waktu, telegram_user_id, nama, nama_csirt, instansi, email, "
            "no_notif, jenis_notifikasi, respon_awal, respon_akhir, keterangan) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                waktu,
                user_id,
                user_data.get("nama", ""),
                user_data.get("nama_csirt", ""),
                user_data.get("instansi", ""),
                user_data.get("email", ""),
                no_notif,
                jenis_notif,
                respon_awal,
                respon_akhir,
                keterangan,
            ),
        )
        profile_db.commit()
    except mysql.connector.Error as err:
        logging.error("Database error saat mencatat log permintaan: {}".format(err))
    finally:
        cursor.close()


def fetch_log_permintaan(start=None, end=None):
    """Mengambil log permintaan dari database profil (opsional per rentang waktu)."""
    check_and_reconnect_profile_db()
    cursor = profile_db.cursor()
    try:
        query = (
            "SELECT id, waktu, telegram_user_id, nama, nama_csirt, instansi, "
            "email, no_notif, jenis_notifikasi, respon_awal, respon_akhir, keterangan "
            "FROM log_permintaan"
        )
        params = ()
        if start is not None and end is not None:
            query += " WHERE waktu >= %s AND waktu < %s"
            params = (start, end)
        query += " ORDER BY id"
        cursor.execute(query, params)
        return [
            {
                "id": row[0],
                "waktu": row[1],
                "telegram_user_id": row[2],
                "nama": row[3],
                "nama_csirt": row[4],
                "instansi": row[5],
                "email": row[6],
                "no_notif": row[7],
                "jenis_notifikasi": row[8],
                "respon_awal": row[9],
                "respon_akhir": row[10],
                "keterangan": row[11]
                or _format_keterangan_log(row[7], row[2]),
                "user_ip": "Telegram",
                "username": "bot",
            }
            for row in cursor.fetchall()
        ]
    finally:
        cursor.close()


def hapus_log_kedaluwarsa(sekarang=None):
    """Retensi harian: hapus log_permintaan yang lebih tua dari LOG_RETENTION_DAYS."""
    check_and_reconnect_profile_db()
    sekarang = sekarang or datetime.now()
    batas = sekarang - timedelta(days=LOG_RETENTION_DAYS)
    cursor = profile_db.cursor()
    try:
        cursor.execute(
            "DELETE FROM log_permintaan WHERE waktu < %s", (batas,)
        )
        profile_db.commit()
        terhapus = cursor.rowcount
        if terhapus:
            logging.info(
                "Retensi log: {} baris log lebih tua dari {} hari dihapus.".format(
                    terhapus, LOG_RETENTION_DAYS
                )
            )
        return terhapus
    except mysql.connector.Error as err:
        logging.warning("Gagal membersihkan log lama: {}".format(err))
        return 0
    finally:
        cursor.close()


def fetch_admin_data():
    """Mengambil notifikasi (DB utama) serta profil & log permintaan (DB profil)."""
    check_and_reconnect_db()
    check_and_reconnect_profile_db()

    cursor = db.cursor()
    try:
        cursor.execute(
            "SELECT no_notif, respon, klasifikasi, id_sh, jam_respon "
            "FROM notifikasi_all ORDER BY no_notif"
        )
        notifications = [
            {
                "no_notif": row[0],
                "respon": row[1],
                "klasifikasi": row[2],
                "id_sh": row[3],
                "jam_respon": row[4],
            }
            for row in cursor.fetchall()
        ]
    finally:
        cursor.close()

    cursor = profile_db.cursor()
    try:
        cursor.execute(
            "SELECT telegram_user_id, nama, nama_csirt, instansi, hp, email "
            "FROM telegram_user_profiles"
        )
        profiles = {
            row[0]: {
                "telegram_user_id": row[0],
                "nama": row[1],
                "nama_csirt": row[2],
                "instansi": row[3],
                "hp": row[4],
                "email": row[5],
            }
            for row in cursor.fetchall()
        }
    finally:
        cursor.close()

    logs = fetch_log_permintaan()
    return notifications, logs, profiles


def build_admin_analytics(notifications, logs, profiles, today=None):
    """Menghitung ringkasan notifikasi, akses hari ini, dan rekap per instansi."""
    today = today or date.today()
    total = len(notifications)
    sudah = [n for n in notifications if n["respon"] in RESPON_SUDAH_DIAKSES]
    belum = [n for n in notifications if n["respon"] not in RESPON_SUDAH_DIAKSES]
    diakses_hari_ini = [
        n for n in sudah if _nilai_tanggal(n["jam_respon"]) == today
    ]
    notif_map = {n["no_notif"]: n for n in notifications}

    log_rows = []
    instansi_stats = {}
    for log in logs:
        if log.get("no_notif") or log.get("telegram_user_id"):
            no_notif = log.get("no_notif")
            telegram_user_id = log.get("telegram_user_id")
        else:
            no_notif, telegram_user_id = parse_akseslog(log.get("keterangan"))
        profile = profiles.get(telegram_user_id) if telegram_user_id else None
        instansi = (
            log.get("instansi")
            or (profile or {}).get("instansi")
            or "Tidak diketahui"
        )
        tanggal = _nilai_tanggal(log.get("waktu"))
        keterangan = log.get("keterangan") or _format_keterangan_log(
            no_notif, telegram_user_id
        )
        log_rows.append(
            {
                **log,
                "no_notif": no_notif,
                "telegram_user_id": telegram_user_id,
                "nama": log.get("nama") or (profile or {}).get("nama", ""),
                "nama_csirt": log.get("nama_csirt")
                or (profile or {}).get("nama_csirt", ""),
                "instansi": instansi,
                "email": log.get("email") or (profile or {}).get("email", ""),
                "keterangan": keterangan,
                "user_ip": log.get("user_ip") or "Telegram",
                "username": log.get("username") or "bot",
                "tanggal": tanggal,
            }
        )
        stats = instansi_stats.setdefault(
            instansi,
            {
                "instansi": instansi,
                "total_permintaan": 0,
                "notifikasi": set(),
                "pengguna": set(),
                "hari_ini": 0,
            },
        )
        stats["total_permintaan"] += 1
        if no_notif:
            stats["notifikasi"].add(no_notif)
        if telegram_user_id:
            stats["pengguna"].add(telegram_user_id)
        if tanggal == today:
            stats["hari_ini"] += 1

    # Instansi yang punya profil tetapi belum pernah melakukan permintaan
    for profile in profiles.values():
        key = profile.get("instansi") or "Tidak diketahui"
        instansi_stats.setdefault(
            key,
            {
                "instansi": key,
                "total_permintaan": 0,
                "notifikasi": set(),
                "pengguna": set(),
                "hari_ini": 0,
            },
        )

    instansi_list = []
    for stats in instansi_stats.values():
        instansi_list.append(
            {
                "instansi": stats["instansi"],
                "total_permintaan": stats["total_permintaan"],
                "jumlah_notifikasi": len(stats["notifikasi"]),
                "jumlah_pengguna": len(stats["pengguna"]),
                "hari_ini": stats["hari_ini"],
            }
        )
    instansi_list.sort(
        key=lambda item: (-item["total_permintaan"], item["instansi"].lower())
    )

    distribusi_respon = {}
    for notif in notifications:
        key = str(notif["respon"])
        distribusi_respon[key] = distribusi_respon.get(key, 0) + 1

    return {
        "today": today,
        "total": total,
        "sudah": len(sudah),
        "belum": len(belum),
        "diakses_hari_ini": len(diakses_hari_ini),
        "permintaan_hari_ini": sum(1 for row in log_rows if row["tanggal"] == today),
        "distribusi_respon": dict(
            sorted(distribusi_respon.items(), key=lambda item: item[0])
        ),
        "notifications": notifications,
        "notifications_map": notif_map,
        "logs": logs,
        "log_rows": log_rows,
        "profiles": profiles,
        "instansi_list": instansi_list,
    }


def format_admin_summary(data):
    today_label = data["today"].strftime("%d/%m/%Y")
    distribusi = ", ".join(
        "{}={}".format(kode, jumlah)
        for kode, jumlah in data["distribusi_respon"].items()
    ) or "-"
    lines = [
        "🛡️ Panel Admin Gov-CSIRT",
        "",
        "📊 Status Password Notifikasi",
        "• Total notifikasi: {}".format(data["total"]),
        "• Sudah diminta password (diakses): {}".format(data["sudah"]),
        "• Belum diminta password: {}".format(data["belum"]),
        "• Rincian nilai respon: {}".format(distribusi),
        "",
        "📅 Hari ini ({})".format(today_label),
        "• Password sudah diakses hari ini: {}".format(data["diakses_hari_ini"]),
        "• Password belum diakses: {}".format(data["belum"]),
        "• Aktivitas permintaan tercatat hari ini: {}".format(
            data["permintaan_hari_ini"]
        ),
        "",
        "🏢 Instansi terdata: {}".format(len(data["instansi_list"])),
    ]
    aktif = [i for i in data["instansi_list"] if i["total_permintaan"] > 0]
    if aktif:
        lines.append("Instansi dengan permintaan:")
        for item in aktif[:10]:
            lines.append(
                "• {}: {} permintaan ({} notifikasi, hari ini {})".format(
                    item["instansi"],
                    item["total_permintaan"],
                    item["jumlah_notifikasi"],
                    item["hari_ini"],
                )
            )
        if len(aktif) > 10:
            lines.append("… dan {} instansi lain".format(len(aktif) - 10))
    return "\n".join(lines)


def format_admin_instansi(data):
    today_label = data["today"].strftime("%d/%m/%Y")
    lines = [
        "🏢 Rekap Per Instansi",
        "Tanggal: {}".format(today_label),
        "",
    ]
    if not data["instansi_list"]:
        lines.append("Belum ada data instansi.")
    for item in data["instansi_list"]:
        lines.append(
            "• {} — total {} permintaan | {} notifikasi | {} pengguna | hari ini {}".format(
                item["instansi"],
                item["total_permintaan"],
                item["jumlah_notifikasi"],
                item["jumlah_pengguna"],
                item["hari_ini"],
            )
        )
    return "\n".join(lines)


def build_export_log_csv(data):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "id",
            "waktu",
            "user_ip",
            "username",
            "keterangan",
            "no_notif",
            "telegram_user_id",
            "nama",
            "nama_csirt",
            "instansi",
            "email",
            "klasifikasi",
            "respon",
            "status_notifikasi",
        ]
    )
    for row in data["log_rows"]:
        notif = data["notifications_map"].get(row["no_notif"], {})
        respon = notif.get("respon")
        if not notif:
            status = ""
        elif respon in RESPON_SUDAH_DIAKSES:
            status = "Sudah diakses"
        else:
            status = "Belum diakses"
        writer.writerow(
            [
                row["id"],
                row["waktu"] if row["waktu"] is not None else "",
                row["user_ip"] or "",
                row["username"] or "",
                row["keterangan"] or "",
                row["no_notif"] or "",
                row["telegram_user_id"] if row["telegram_user_id"] else "",
                row["nama"],
                row["nama_csirt"],
                row["instansi"],
                row["email"],
                notif.get("klasifikasi", ""),
                "" if respon is None else respon,
                status,
            ]
        )
    return output.getvalue().encode("utf-8")


def build_export_notifikasi_csv(data):
    last_requester = {}
    for row in data["log_rows"]:
        if row["no_notif"]:
            last_requester[row["no_notif"]] = row

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "no_notif",
            "status",
            "respon",
            "klasifikasi",
            "id_sh",
            "jam_respon",
            "pemohon_terakhir_telegram_user_id",
            "pemohon_terakhir_nama",
            "pemohon_terakhir_instansi",
        ]
    )
    for notif in data["notifications"]:
        respon = notif["respon"]
        status = "Sudah diakses" if respon in RESPON_SUDAH_DIAKSES else "Belum diakses"
        requester = last_requester.get(notif["no_notif"], {})
        writer.writerow(
            [
                notif["no_notif"],
                status,
                "" if respon is None else respon,
                notif["klasifikasi"] or "",
                notif["id_sh"] if notif["id_sh"] is not None else "",
                notif["jam_respon"] if notif["jam_respon"] is not None else "",
                requester.get("telegram_user_id") or "",
                requester.get("nama", ""),
                requester.get("instansi", ""),
            ]
        )
    return output.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# Laporan log harian otomatis (periode 16:00 -> 16:00) & retensi
# ---------------------------------------------------------------------------
def periode_laporan_log_harian(now=None):
    """Periode laporan 24 jam berakhir pada jam laporan terakhir (default 16:00)."""
    now = now or datetime.now()
    akhir = now.replace(
        hour=LOG_REPORT_HOUR,
        minute=LOG_REPORT_MINUTE,
        second=0,
        microsecond=0,
    )
    if akhir > now:
        akhir -= timedelta(days=1)
    mulai = akhir - timedelta(days=1)
    return mulai, akhir


def seconds_until_next_log_report(now=None):
    """Jumlah detik sampai jadwal laporan log harian berikutnya."""
    now = now or datetime.now()
    target = now.replace(
        hour=LOG_REPORT_HOUR,
        minute=LOG_REPORT_MINUTE,
        second=0,
        microsecond=0,
    )
    if target <= now:
        target += timedelta(days=1)
    return max(0.0, (target - now).total_seconds())


def build_laporan_log_csv(rows):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "id",
            "waktu",
            "telegram_user_id",
            "nama",
            "nama_csirt",
            "instansi",
            "email",
            "no_notif",
            "jenis_notifikasi",
            "respon_awal",
            "respon_akhir",
            "keterangan",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row.get("id", ""),
                row.get("waktu") if row.get("waktu") is not None else "",
                row.get("telegram_user_id") or "",
                row.get("nama", ""),
                row.get("nama_csirt", ""),
                row.get("instansi", ""),
                row.get("email", ""),
                row.get("no_notif", ""),
                row.get("jenis_notifikasi", ""),
                "" if row.get("respon_awal") is None else row.get("respon_awal"),
                "" if row.get("respon_akhir") is None else row.get("respon_akhir"),
                row.get("keterangan", ""),
            ]
        )
    return output.getvalue().encode("utf-8")


def format_caption_laporan_log(rows, start, end):
    total = len(rows)
    notif_unik = {r.get("no_notif") for r in rows if r.get("no_notif")}
    pengguna_unik = {
        r.get("telegram_user_id")
        for r in rows
        if r.get("telegram_user_id")
    }
    per_instansi = {}
    for row in rows:
        kunci = row.get("instansi") or "Tidak diketahui"
        per_instansi[kunci] = per_instansi.get(kunci, 0) + 1
    lines = [
        "📋 Laporan Log Harian Gov-CSIRT",
        "Periode: {} – {}".format(
            start.strftime("%d/%m/%Y %H:%M"),
            end.strftime("%d/%m/%Y %H:%M"),
        ),
        "Total permintaan: {}".format(total),
        "Notifikasi unik: {}".format(len(notif_unik)),
        "Pengguna unik: {}".format(len(pengguna_unik)),
    ]
    if per_instansi:
        lines.append("Per instansi:")
        for instansi, jumlah in sorted(
            per_instansi.items(), key=lambda item: (-item[1], item[0].lower())
        )[:10]:
            lines.append("• {}: {}".format(instansi, jumlah))
        if len(per_instansi) > 10:
            lines.append("… dan {} instansi lain".format(len(per_instansi) - 10))
    return "\n".join(lines)[:1000]


async def kirim_laporan_log_harian(bot, now=None):
    """Mengirim CSV log periode 16:00->16:00 ke LOG_REPORT_CHAT_ID."""
    mulai, akhir = periode_laporan_log_harian(now)
    rows = fetch_log_permintaan(mulai, akhir)
    content = build_laporan_log_csv(rows)
    filename = "log_harian_govcsirt_{}_{}.csv".format(
        mulai.strftime("%Y%m%d_%H%M"), akhir.strftime("%Y%m%d_%H%M")
    )
    caption = format_caption_laporan_log(rows, mulai, akhir)
    buffer = io.BytesIO(content)
    buffer.name = filename
    await bot.send_document(
        chat_id=LOG_REPORT_CHAT_ID, document=buffer, caption=caption
    )
    return {
        "start": mulai,
        "end": akhir,
        "rows": rows,
        "filename": filename,
        "caption": caption,
        "content": content,
    }


async def daily_log_report_loop(application):
    """Task latar: tiap hari pada jam laporan kirim log 24 jam terakhir & retensi."""
    logging.info(
        "Penjadwal laporan log harian aktif: jam %02d:%02d, chat %s, retensi %s hari",
        LOG_REPORT_HOUR,
        LOG_REPORT_MINUTE,
        LOG_REPORT_CHAT_ID,
        LOG_RETENTION_DAYS,
    )
    hapus_log_kedaluwarsa()
    while True:
        await asyncio.sleep(seconds_until_next_log_report())
        try:
            info = await kirim_laporan_log_harian(application.bot)
            logging.info(
                "Laporan log harian terkirim: %s baris (%s s.d. %s)",
                len(info["rows"]),
                info["start"],
                info["end"],
            )
        except Exception as err:
            logging.error("Gagal mengirim laporan log harian: {}".format(err))
        hapus_log_kedaluwarsa()
        # Beri jeda singkat agar pemicu tidak berulang pada detik yang sama
        await asyncio.sleep(1)


async def post_init(application):
    application.bot_data["log_report_task"] = asyncio.create_task(
        daily_log_report_loop(application)
    )


# ---------------------------------------------------------------------------
# Handler panel admin (hanya ADMIN_USER_ID)
# ---------------------------------------------------------------------------
def admin_menu_keyboard():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🔄 Muat Ulang", callback_data="admin_summary"
                ),
                InlineKeyboardButton(
                    "🏢 Per Instansi", callback_data="admin_instansi"
                ),
            ],
            [
                InlineKeyboardButton(
                    "📥 Export Log (CSV)", callback_data="admin_export_log"
                ),
                InlineKeyboardButton(
                    "📥 Export Notifikasi (CSV)",
                    callback_data="admin_export_notif",
                ),
            ],
        ]
    )


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/admin — panel admin khusus ADMIN_USER_ID."""
    if update.message.from_user.id != ADMIN_USER_ID:
        await update.message.reply_text(
            "Akses ditolak. Panel admin hanya untuk admin Gov-CSIRT."
        )
        return
    try:
        notifications, logs, profiles = fetch_admin_data()
        data = build_admin_analytics(notifications, logs, profiles)
    except mysql.connector.Error as err:
        logging.error("Database error pada panel admin: {}".format(err))
        await update.message.reply_text(
            "Terjadi kesalahan pada database saat memuat panel admin."
        )
        return
    await update.message.reply_text(
        format_admin_summary(data), reply_markup=admin_menu_keyboard()
    )


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menangani tombol panel admin."""
    query = update.callback_query
    await query.answer()

    if query.from_user.id != ADMIN_USER_ID:
        await query.message.reply_text(
            "Akses ditolak. Panel admin hanya untuk admin Gov-CSIRT."
        )
        return

    try:
        notifications, logs, profiles = fetch_admin_data()
        data = build_admin_analytics(notifications, logs, profiles)
    except mysql.connector.Error as err:
        logging.error("Database error pada panel admin: {}".format(err))
        await query.message.reply_text(
            "Terjadi kesalahan pada database saat memuat panel admin."
        )
        return

    if query.data == "admin_instansi":
        await query.edit_message_text(
            format_admin_instansi(data), reply_markup=admin_menu_keyboard()
        )
        return

    if query.data == "admin_summary":
        await query.edit_message_text(
            format_admin_summary(data), reply_markup=admin_menu_keyboard()
        )
        return

    if query.data in ("admin_export_log", "admin_export_notif"):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if query.data == "admin_export_log":
            content = build_export_log_csv(data)
            filename = "akseslog_govcsirt_{}.csv".format(timestamp)
            caption = "Export log akses Gov-CSIRT ({} baris).".format(
                len(data["log_rows"])
            )
        else:
            content = build_export_notifikasi_csv(data)
            filename = "notifikasi_govcsirt_{}.csv".format(timestamp)
            caption = "Export status notifikasi Gov-CSIRT ({} notifikasi).".format(
                data["total"]
            )
        buffer = io.BytesIO(content)
        buffer.name = filename
        await context.bot.send_document(
            chat_id=query.message.chat_id,
            document=buffer,
            caption=caption,
        )


# ---------------------------------------------------------------------------
# Handler bot
# ---------------------------------------------------------------------------
def build_main_menu():
    keyboard = [
        [
            InlineKeyboardButton(
                "Permintaan Password Notifikasi", callback_data="password_request"
            )
        ],
        [
            InlineKeyboardButton(
                "Aduan/Diskusi/Lainnya", url=CONTACT_URL
            )
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


async def send_welcome(message):
    await message.reply_text(WELCOME_TEXT, reply_markup=build_main_menu())


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Fungsi untuk /start dengan pilihan menu."""
    user_id = update.message.from_user.id
    # Bersihkan sesi yang belum selesai agar mulai dari awal
    user_data_status.pop(user_id, None)
    user_data_cache.pop(user_id, None)
    user_data_step.pop(user_id, None)
    user_question_message_ids.pop(user_id, None)
    user_attempts.pop(user_id, None)

    await send_welcome(update.message)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menangani callback data dari tombol pilihan."""
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id

    if query.data == "password_request":
        track_message(user_id, query.message.message_id)
        profile = get_user_profile(user_id)

        if profile:
            # Data diri sudah pernah diisi dan melekat ke user_id ini
            await query.edit_message_text(
                "Terimakasih telah menghubungi Gov-CSIRT."
            )
            user_data_cache[user_id] = profile
            user_data_step.pop(user_id, None)
            user_data_status[user_id] = "awaiting_no_notif"
            sent_message = await query.message.reply_text(
                format_recap_data_diri(profile, sudah_tercatat=True)
            )
            if sent_message is not None:
                track_message(user_id, sent_message.message_id)
        else:
            await query.edit_message_text(
                "Terimakasih telah menghubungi Gov-CSIRT.\n"
                "Mohon berkenan untuk mengisi data diri."
            )
            user_data_cache[user_id] = {}
            user_data_step[user_id] = 0
            user_data_status[user_id] = "awaiting_data"
            await ask_question(
                query.message, user_id, FIELD_QUESTIONS[DATA_FLOW[0]]
            )


async def ask_question(message, user_id, text):
    """Mengirim pertanyaan dan menyimpan message_id bubble pertanyaan."""
    sent_message = await message.reply_text(text)
    if sent_message is not None:
        user_question_message_ids[user_id] = sent_message.message_id
    return sent_message


def track_message(user_id, message_id):
    """Mencatat message_id yang akan dihapus saat cleanup riwayat."""
    if message_id is None:
        return
    ids = user_history_message_ids.setdefault(user_id, [])
    if message_id not in ids:
        ids.append(message_id)


async def reply_track(update, user_id, text, **kwargs):
    """Membalas pengguna sekaligus mencatat message_id untuk cleanup."""
    sent_message = await update.message.reply_text(text, **kwargs)
    if sent_message is not None:
        track_message(user_id, sent_message.message_id)
    return sent_message


async def delete_message_safe(context, chat_id, message_id, label):
    """Menghapus satu bubble; kegagalan hanya dicatat sebagai warning."""
    if message_id is None:
        return
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception as err:
        logging.warning("Gagal menghapus {}: {}".format(label, err))


async def _delete_history_later(context, chat_id, message_ids, kirim_skm=False):
    await asyncio.sleep(HISTORY_CLEANUP_DELAY_SECONDS)
    for message_id in message_ids:
        await delete_message_safe(
            context, chat_id, message_id, "pesan riwayat chat"
        )
    # SKM dikirim setelah riwayat chat selesai dihapus otomatis,
    # lalu SKM sendiri ikut dihapus setelah jeda yang sama (default 60 detik).
    if kirim_skm:
        try:
            skm_message = await context.bot.send_message(
                chat_id=chat_id,
                text=SURVEY_MESSAGE_SPOILER,
                parse_mode="HTML",
            )
        except Exception as err:
            logging.warning("Gagal mengirim pesan SKM: {}".format(err))
        else:
            if skm_message is not None:
                await asyncio.sleep(HISTORY_CLEANUP_DELAY_SECONDS)
                await delete_message_safe(
                    context, chat_id, skm_message.message_id, "pesan SKM"
                )


def schedule_history_cleanup(context, user_id, chat_id, kirim_skm=False):
    """Menjadwalkan penghapusan riwayat chat lalu mengirim SKM bila perlu."""
    message_ids = user_history_message_ids.pop(user_id, [])
    if not message_ids and not kirim_skm:
        return
    asyncio.create_task(
        _delete_history_later(context, chat_id, message_ids, kirim_skm)
    )


def format_recap_data_diri(user_data, sudah_tercatat=False):
    """Menyusun ringkasan data diri dalam satu pesan."""
    intro = (
        "Data diri Anda sudah tercatat pada sistem Gov-CSIRT."
        if sudah_tercatat
        else "Terima kasih telah mengisi data diri."
    )
    return (
        f"{intro}\n\n"
        "Ringkasan data diri Anda:\n"
        "a. Nama lengkap: {}\n"
        "b. Nama CSIRT: {}\n"
        "c. Asal instansi: {}\n"
        "d. No. HP: {}\n"
        "e. Email: {}\n\n"
        "Silakan masukkan Token Notifikasi"
    ).format(
        user_data.get("nama", ""),
        user_data.get("nama_csirt", ""),
        user_data.get("instansi", ""),
        user_data.get("hp", ""),
        user_data.get("email", ""),
    )


async def handle_data_diri_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menangani jawaban data diri satu per satu sesuai urutan DATA_FLOW."""
    user_id = update.message.from_user.id
    jawaban = update.message.text.strip()
    step_key = DATA_FLOW[user_data_step[user_id]]

    # Hapus bubble jawaban pengguna beserta bubble pertanyaan sebelumnya
    await delete_message_safe(
        context,
        update.message.chat_id,
        update.message.message_id,
        "pesan jawaban data diri pengguna",
    )
    question_message_id = user_question_message_ids.pop(user_id, None)
    await delete_message_safe(
        context,
        update.message.chat_id,
        question_message_id,
        "pesan pertanyaan data diri",
    )

    if not jawaban:
        await ask_question(
            update.message,
            user_id,
            "Jawaban tidak boleh kosong. " + FIELD_QUESTIONS[step_key],
        )
        return

    if step_key == "hp" and not re.fullmatch(r"\+?\d{10,15}", jawaban):
        await ask_question(
            update.message,
            user_id,
            "Format nomor HP tidak sesuai. Silakan tulis nomor HP Anda kembali "
            "(contoh: 081234567890):",
        )
        return

    if step_key == "email" and not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+", jawaban
    ):
        await ask_question(
            update.message,
            user_id,
            "Format email tidak sesuai. Silakan tulis email Anda kembali:",
        )
        return

    user_data_cache.setdefault(user_id, {})[step_key] = jawaban
    next_step = user_data_step[user_id] + 1

    if next_step < len(DATA_FLOW):
        user_data_step[user_id] = next_step
        await ask_question(
            update.message, user_id, FIELD_QUESTIONS[DATA_FLOW[next_step]]
        )
    else:
        user_data_step.pop(user_id, None)
        user_data_status[user_id] = "awaiting_no_notif"
        save_user_profile(user_id, user_data_cache[user_id])
        sent_message = await update.message.reply_text(
            format_recap_data_diri(user_data_cache[user_id])
        )
        if sent_message is not None:
            track_message(user_id, sent_message.message_id)


async def handle_data_diri(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menangani input data diri bertahap dan token notifikasi."""
    user_id = update.message.from_user.id
    status = user_data_status.get(user_id)

    if status == "awaiting_data":
        await handle_data_diri_step(update, context)

    elif status == "awaiting_no_notif":
        await handle_no_notif(update, context)

    else:
        # Pesan apa pun tanpa sesi aktif langsung dijawab sambutan + menu
        await send_welcome(update.message)


# ---------------------------------------------------------------------------
# Dekripsi token
# ---------------------------------------------------------------------------
def decryptGCM(data, key):
    """Fungsi dekripsi AES GCM."""
    try:
        # Mendekode data yang diterima dalam base64
        data = base64.b64decode(data)

        # Memisahkan nonce, data terenkripsi, dan tag
        nonce = data[:12]  # 12 byte pertama adalah nonce
        encrypted = data[12:-16]  # Bagian tengah adalah data terenkripsi
        tag = data[-16:]  # 16 byte terakhir adalah tag autentikasi

        # Dekripsi data dengan AES-256-GCM
        cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
        decrypted_data = cipher.decrypt_and_verify(encrypted, tag)

        return decrypted_data.decode("utf-8")
    except Exception:
        # Menangani kesalahan dekripsi jika input tidak valid
        return None


def escape_markdown_v2(text):
    """Fungsi untuk men-escape karakter khusus dalam MarkdownV2."""
    return re.sub(r"([_*[\]()~`>#+\-=|{}.!])", r"\\\1", text)


# ---------------------------------------------------------------------------
# Penanganan token notifikasi
# ---------------------------------------------------------------------------
async def handle_no_notif(update: Update, context: ContextTypes.DEFAULT_TYPE):
    no_notif = update.message.text.strip()
    user_id = update.message.from_user.id
    # Catat bubble token pengguna untuk dibersihkan setelah password terkirim
    track_message(user_id, update.message.message_id)

    # Menginisialisasi jumlah kesalahan jika belum ada di cache
    if user_id not in user_attempts:
        user_attempts[user_id] = {"attempts": 0, "active_session": True}

    # Jika jumlah kesalahan sudah mencapai 3, hentikan sesi dan kembali ke awal
    if user_attempts[user_id]["attempts"] >= 3:
        await reply_track(
            update,
            user_id,
            "Sesi Anda telah dihentikan karena terlalu banyak kesalahan input. Silakan mulai kembali.",
        )
        user_attempts[user_id]["attempts"] = 0  # Reset kesalahan
        if user_id in user_data_status:
            del user_data_status[user_id]
        if user_id in user_data_cache:
            del user_data_cache[user_id]
        user_question_message_ids.pop(user_id, None)
        return

    # Memeriksa apakah input merupakan base64 yang valid
    try:
        base64.b64decode(no_notif)
    except Exception:
        user_attempts[user_id]["attempts"] += 1
        remaining_attempts = 3 - user_attempts[user_id]["attempts"]
        await reply_track(
            update,
            user_id,
            f"Token yang Anda masukkan tidak valid. Anda memiliki {remaining_attempts} percobaan lagi.",
        )
        return

    no_notif = decryptGCM(no_notif, key)
    jenis_notif = ""

    logging.info("Menerima input no_notif dari user: {}".format(user_id))

    if no_notif:
        # Periksa dan lakukan reconnect jika diperlukan
        check_and_reconnect_db()
        cursor = db.cursor()

        try:
            cursor.execute(
                "SELECT password, respon, klasifikasi.klasifikasi FROM notifikasi_all "
                "INNER JOIN klasifikasi on notifikasi_all.klasifikasi = klasifikasi.kode "
                "WHERE no_notif = %s",
                (no_notif,),
            )
            result = cursor.fetchone()

            if result:
                password, respon, klasifikasi = result
                jenis_notif = klasifikasi
                escaped_password = escape_markdown_v2(password)
                current_datetime = datetime.now()
                await reply_track(
                    update,
                    user_id,
                    f"Berikut password dokumen notifikasi tersebut:\n||{escaped_password}||",
                    parse_mode="MarkdownV2",
                )

                # Get user email from cached data
                user_email = (
                    user_data_cache[user_id].get("email", "").strip()
                    if user_id in user_data_cache
                    else ""
                )

                # 1. Tentukan kondisi awal: apakah user dikecualikan?
                is_excluded = user_id in EXCLUDED_USERS
                is_bssn_email = "@bssn.go.id" in user_email.lower()

                # Tambahkan variabel flag untuk mengizinkan bypass khusus BSSN
                allow_bssn_bypass = False

                if is_bssn_email:
                    # Ambil nilai id_sh dari database berdasarkan no_notif
                    cursor.execute(
                        "SELECT id_sh FROM notifikasi_all WHERE no_notif = %s",
                        (no_notif,),
                    )
                    result = cursor.fetchone()
                    if result:
                        id_sh = result[0]
                        # Jika id_sh sesuai kriteria, set flag bypass ke True
                        if id_sh in BSSN_BYPASS_ID_SH:
                            allow_bssn_bypass = True

                # Cek apakah user_id termasuk dalam daftar yang dikecualikan atau
                # email mengandung @bssn.go.id
                survei_perlu_dikirim = False
                new_respon = respon
                status_keterangan = "status respon tidak berubah"
                if not is_excluded and (not is_bssn_email or allow_bssn_bypass):
                    # Lakukan update hanya jika user_id tidak termasuk daftar
                    # pengecualian dan email bukan @bssn.go.id
                    if respon == 0 or respon == 6:
                        new_respon = 1
                    elif respon == 7:
                        new_respon = 8
                    else:
                        new_respon = respon

                    if new_respon != respon:
                        # Update status respon
                        cursor.execute(
                            "UPDATE notifikasi_all SET respon = %s, jam_respon=%s "
                            "WHERE no_notif = %s",
                            (new_respon, current_datetime, no_notif),
                        )
                        db.commit()
                        status_keterangan = "respon diubah {} menjadi {}".format(
                            respon, new_respon
                        )

                        # Tambahkan query INSERT setelah update berhasil
                        try:
                            cursor.execute(
                                "INSERT INTO akseslog (user_ip, username, keterangan, waktu) "
                                "VALUES (%s, %s, %s, CURRENT_TIME())",
                                (
                                    "Telegram",
                                    "bot",
                                    f"ubah status no_notif: {no_notif} (telegram user_id: {user_id})",
                                ),
                            )
                            db.commit()
                        except mysql.connector.Error as err:
                            logging.error(
                                "Database error during INSERT: {}".format(err)
                            )
                            await reply_track(
                                update,
                                user_id,
                                "Terjadi kesalahan saat mencatat log ke database.",
                            )
                    else:
                        survei_perlu_dikirim = True
                else:
                    # Jika user termasuk dalam daftar pengecualian, beri pesan
                    # tanpa update database
                    survei_perlu_dikirim = True
                    status_keterangan = "dikecualikan / bypass BSSN tidak aktif"

                # Catat log ke database profil untuk panel admin & laporan harian
                catat_log_permintaan(
                    user_id,
                    user_data_cache.get(user_id, {}),
                    no_notif,
                    jenis_notif,
                    respon,
                    new_respon,
                    status_keterangan,
                    current_datetime,
                )

                await reply_track(update, user_id, FINAL_THANKS_TEXT)

                if user_id in user_data_cache:
                    try:
                        await forward_user_data(
                            update,
                            user_data_cache[user_id],
                            no_notif,
                            jenis_notif,
                            context,
                        )
                    except Exception as err:
                        logging.error(
                            "Gagal meneruskan data pengguna ke channel: {}".format(err)
                        )

                # Riwayat dihapus otomatis; SKM dikirim setelah penghapusan selesai
                schedule_history_cleanup(
                    context,
                    user_id,
                    update.message.chat_id,
                    kirim_skm=SEND_SKM and survei_perlu_dikirim,
                )

            else:
                await reply_track(
                    update, user_id, "Token yang anda inputkan tidak valid."
                )
                await reply_track(
                    update, user_id, "Terima kasih telah menghubungi Gov-CSIRT."
                )
        except mysql.connector.Error as err:
            logging.error("Database error: {}".format(err))
            await reply_track(
                update, user_id, "Terjadi kesalahan pada database."
            )
        finally:
            cursor.close()
            if user_id in user_data_status:
                del user_data_status[user_id]
            if user_id in user_data_cache:
                del user_data_cache[user_id]
            user_question_message_ids.pop(user_id, None)

    else:
        # Jika dekripsi gagal, beri tahu pengguna dan tambahkan ke kesalahan
        user_attempts[user_id]["attempts"] += 1
        remaining_attempts = 3 - user_attempts[user_id]["attempts"]
        await reply_track(
            update,
            user_id,
            f"Token yang Anda masukkan tidak valid. Anda memiliki {remaining_attempts} percobaan lagi.",
        )


async def forward_user_data(
    update: Update,
    user_data: dict,
    no_notif: str,
    jenis_notif: str,
    context: ContextTypes.DEFAULT_TYPE,
):
    """Meneruskan data diri beserta no_notif dan informasi pengguna ke channel."""
    user = update.message.from_user
    user_info = (
        f"User ID: {user.id}\n"
        f"Nama: {user.first_name} {user.last_name or ''}\n"
        f"Username: @{user.username or 'Tidak ada username'}"
    )

    formatted_data = (
        "[PERMINTAAN PASSWORD]\n{}\n\n"
        "Informasi Pengguna:\n{}\n\n"
        "Data Diri Pengguna:\n"
        "a. Nama lengkap: {}\n"
        "b. Nama CSIRT: {}\n"
        "c. Asal instansi: {}\n"
        "d. No. HP: {}\n"
        "e. Email: {}\n\n"
        "Nomor Notifikasi: {}\n"
        "Jenis Notifikasi: {}"
    ).format(
        datetime.now(),
        user_info,
        user_data.get("nama", ""),
        user_data.get("nama_csirt", ""),
        user_data.get("instansi", ""),
        user_data.get("hp", ""),
        user_data.get("email", ""),
        no_notif,
        jenis_notif,
    )

    await context.bot.send_message(chat_id=CHANNEL_ID, text=formatted_data)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logging.error("Exception while handling an update:", exc_info=context.error)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    application = (
        Application.builder().token(TOKEN).post_init(post_init).build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_panel))
    application.add_handler(
        CallbackQueryHandler(admin_callback, pattern=r"^admin_")
    )
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_data_diri)
    )
    application.add_error_handler(error_handler)

    logging.info("Memulai bot Telegram Gov-CSIRT v%s...", VERSION)
    application.run_polling()


if __name__ == "__main__":
    main()
