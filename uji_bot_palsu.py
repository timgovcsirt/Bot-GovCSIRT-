"""
Uji fungsional bot_password_govcsirt.py menggunakan database palsu (in-memory)
dan Telegram palsu (tanpa jaringan). Jalankan:

    python3 uji_bot_palsu.py
"""

import asyncio
import base64
import csv
import io
import os
import sys
import types
from datetime import date, datetime, timedelta

from Crypto.Cipher import AES

# ---------------------------------------------------------------------------
# 1. Konfigurasi environment untuk pengujian (sebelum import bot)
# ---------------------------------------------------------------------------
AES_KEY_BYTES = bytes(range(32))
AES_KEY_HEX = AES_KEY_BYTES.hex()
CHANNEL_ID = -1001234567890

os.environ["TELEGRAM_BOT_TOKEN"] = "TEST-TOKEN"
os.environ["TELEGRAM_CHANNEL_ID"] = str(CHANNEL_ID)
os.environ["DB_HOST"] = "localhost"
os.environ["DB_USER"] = "root"
os.environ["DB_PASSWORD"] = "test-db-pass"
os.environ["DB_NAME"] = "sidatu"

PROFILE_DB_NAME = "govcsirt_profil_db"
os.environ["PROFILE_DB_HOST"] = "profil-host"
os.environ["PROFILE_DB_USER"] = "profil_user"
os.environ["PROFILE_DB_PASSWORD"] = "profil-pass"
os.environ["PROFILE_DB_NAME"] = PROFILE_DB_NAME

os.environ["AES_KEY"] = AES_KEY_HEX
os.environ["EXCLUDED_USERS"] = "777"
os.environ["BSSN_BYPASS_ID_SH"] = "2476,894"
os.environ["CONTACT_URL"] = "https://t.me/GovCSIRT_ID"
os.environ["HISTORY_CLEANUP_DELAY_SECONDS"] = "0.05"


# ---------------------------------------------------------------------------
# 2. Database palsu (in-memory)
# ---------------------------------------------------------------------------
class FakeDatabase:
    def __init__(self):
        self.reset()

    def reset(self, keep_profiles=False):
        if not keep_profiles:
            self.profiles = {}
        self.notifikasi = {
            "NOTIF-001": {
                "password": "P@ss!2026",
                "respon": 0,
                "klasifikasi": "K01",
                "id_sh": 100,
            },
            "NOTIF-002": {
                "password": "Rahasia#7",
                "respon": 1,
                "klasifikasi": "K02",
                "id_sh": 200,
            },
            "NOTIF-003": {
                "password": "BssnPass99",
                "respon": 7,
                "klasifikasi": "K01",
                "id_sh": 2476,
            },
            "NOTIF-004": {
                "password": "BssnNoBypass",
                "respon": 0,
                "klasifikasi": "K01",
                "id_sh": 999,
            },
            "NOTIF-005": {
                "password": "ExcludedPass",
                "respon": 6,
                "klasifikasi": "K02",
                "id_sh": 300,
            },
            "NOTIF-006": {
                "password": "ChannelFail1",
                "respon": 6,
                "klasifikasi": "K01",
                "id_sh": 400,
            },
        }
        self.klasifikasi = {
            "K01": "Anomali Trafik",
            "K02": "Malware",
        }
        self.akseslog = []
        self.log_permintaan = []


DB = FakeDatabase()
executed_queries = []
created_databases = []
created_tables = []


class FakeCursor:
    def __init__(self, db, database):
        self.db = db
        self.database = database
        self._result = None
        self._results = None
        self.rowcount = 0
        self.closed = False

    def execute(self, query, params=None):
        q = " ".join(query.split())
        params = params or ()
        executed_queries.append((q, params, self.database))

        if "notifikasi_all" in q or "akseslog" in q:
            if self.database not in ("sidatu", "sidatu_baru_test"):
                raise AssertionError(
                    "Query database utama dijalankan di DB yang salah: " + str(self.database)
                )
        if "telegram_user_profiles" in q or "log_permintaan" in q:
            if self.database not in (PROFILE_DB_NAME, "govcsirt_profil_baru_test"):
                raise AssertionError(
                    "Query profil/log harus lewat DB terpisah, bukan: " + str(self.database)
                )

        if q.startswith("CREATE DATABASE IF NOT EXISTS "):
            parts = q.split("`")
            name = parts[1] if len(parts) > 1 else q.split()[-1]
            created_databases.append(name)
            self._result = None

        elif q.startswith("CREATE TABLE IF NOT EXISTS "):
            name = q.split("CREATE TABLE IF NOT EXISTS ", 1)[1].split(" ", 1)[0]
            created_tables.append(name)
            self._result = None

        elif q.startswith(
            "SELECT password, respon, klasifikasi.klasifikasi FROM notifikasi_all"
        ):
            no_notif = params[0]
            row = self.db.notifikasi.get(no_notif)
            if row and row["klasifikasi"] in self.db.klasifikasi:
                self._result = (
                    row["password"],
                    row["respon"],
                    self.db.klasifikasi[row["klasifikasi"]],
                )
            else:
                self._result = None

        elif q.startswith("SELECT id_sh FROM notifikasi_all"):
            no_notif = params[0]
            row = self.db.notifikasi.get(no_notif)
            self._result = (row["id_sh"],) if row else None

        elif q.startswith("UPDATE notifikasi_all SET respon"):
            new_respon, jam_respon, no_notif = params
            self.db.notifikasi[no_notif]["respon"] = new_respon
            self.db.notifikasi[no_notif]["jam_respon"] = jam_respon

        elif q.startswith("INSERT INTO akseslog"):
            user_ip, username, keterangan = params
            self.db.akseslog.append(
                {
                    "user_ip": user_ip,
                    "username": username,
                    "keterangan": keterangan,
                    "waktu": datetime.now().strftime("%H:%M:%S"),
                }
            )

        elif q.startswith("SELECT nama, nama_csirt, instansi, hp, email FROM telegram_user_profiles"):
            profile = self.db.profiles.get(params[0])
            if profile:
                self._result = (
                    profile["nama"],
                    profile["nama_csirt"],
                    profile["instansi"],
                    profile["hp"],
                    profile["email"],
                )
            else:
                self._result = None

        elif q.startswith("INSERT INTO telegram_user_profiles"):
            user_id, nama, nama_csirt, instansi, hp, email = params
            self.db.profiles[user_id] = {
                "nama": nama,
                "nama_csirt": nama_csirt,
                "instansi": instansi,
                "hp": hp,
                "email": email,
            }

        elif q.startswith(
            "SELECT no_notif, respon, klasifikasi, id_sh, jam_respon FROM notifikasi_all"
        ):
            self._results = [
                (
                    no,
                    row["respon"],
                    row["klasifikasi"],
                    row["id_sh"],
                    row.get("jam_respon"),
                )
                for no, row in sorted(self.db.notifikasi.items())
            ]

        elif q.startswith(
            "SELECT id, user_ip, username, keterangan, waktu FROM akseslog"
        ):
            self._results = [
                (
                    index + 1,
                    log.get("user_ip"),
                    log.get("username"),
                    log.get("keterangan"),
                    log.get("waktu"),
                )
                for index, log in enumerate(self.db.akseslog)
            ]

        elif q.startswith(
            "SELECT telegram_user_id, nama, nama_csirt, instansi, hp, email "
            "FROM telegram_user_profiles"
        ):
            self._results = [
                (
                    uid,
                    profile.get("nama"),
                    profile.get("nama_csirt"),
                    profile.get("instansi"),
                    profile.get("hp"),
                    profile.get("email"),
                )
                for uid, profile in sorted(self.db.profiles.items())
            ]

        elif q.startswith("INSERT INTO log_permintaan"):
            (
                waktu,
                telegram_user_id,
                nama,
                nama_csirt,
                instansi,
                email,
                no_notif,
                jenis_notifikasi,
                respon_awal,
                respon_akhir,
                keterangan,
            ) = params
            self.db.log_permintaan.append(
                {
                    "id": len(self.db.log_permintaan) + 1,
                    "waktu": waktu,
                    "telegram_user_id": telegram_user_id,
                    "nama": nama,
                    "nama_csirt": nama_csirt,
                    "instansi": instansi,
                    "email": email,
                    "no_notif": no_notif,
                    "jenis_notifikasi": jenis_notifikasi,
                    "respon_awal": respon_awal,
                    "respon_akhir": respon_akhir,
                    "keterangan": keterangan,
                }
            )
            self.rowcount = 1

        elif q.startswith(
            "SELECT id, waktu, telegram_user_id, nama, nama_csirt, instansi, "
            "email, no_notif, jenis_notifikasi, respon_awal, respon_akhir, keterangan "
            "FROM log_permintaan"
        ):
            rows = sorted(self.db.log_permintaan, key=lambda item: item["id"])
            if "WHERE waktu >= %s AND waktu < %s" in q:
                mulai, akhir = params
                rows = [
                    row for row in rows
                    if row["waktu"] is not None and mulai <= row["waktu"] < akhir
                ]
            self._results = [
                (
                    row["id"],
                    row["waktu"],
                    row["telegram_user_id"],
                    row["nama"],
                    row["nama_csirt"],
                    row["instansi"],
                    row["email"],
                    row["no_notif"],
                    row["jenis_notifikasi"],
                    row["respon_awal"],
                    row["respon_akhir"],
                    row["keterangan"],
                )
                for row in rows
            ]

        elif q.startswith("DELETE FROM log_permintaan WHERE waktu < %s"):
            batas = params[0]
            lama = [
                row for row in self.db.log_permintaan
                if row["waktu"] is not None and row["waktu"] < batas
            ]
            self.db.log_permintaan = [
                row for row in self.db.log_permintaan if row not in lama
            ]
            self.rowcount = len(lama)

        else:
            raise AssertionError("Query tidak dikenali oleh fake DB: " + q)

    def fetchone(self):
        return self._result

    def fetchall(self):
        return list(self._results or [])

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, db, database):
        self.db = db
        self.database = database
        self.connected = True

    def is_connected(self):
        return self.connected

    def cursor(self):
        return FakeCursor(self.db, self.database)

    def commit(self):
        pass

    def close(self):
        self.connected = False


# Injection modul mysql.connector palsu sebelum import bot
fake_mysql = types.ModuleType("mysql")
fake_connector = types.ModuleType("mysql.connector")


class FakeMysqlError(Exception):
    pass


connect_calls = []


def fake_connect(**kwargs):
    connect_calls.append(dict(kwargs))
    return FakeConnection(DB, kwargs.get("database"))


fake_connector.Error = FakeMysqlError
fake_connector.connect = fake_connect
fake_mysql.connector = fake_connector
sys.modules["mysql"] = fake_mysql
sys.modules["mysql.connector"] = fake_connector

import bot_password_govcsirt as bot  # noqa: E402

import logging  # noqa: E402

logging.disable(logging.CRITICAL)


# ---------------------------------------------------------------------------
# 3. Objek Telegram palsu
# ---------------------------------------------------------------------------
class FakeUser:
    def __init__(self, user_id, first_name="Budi", last_name="Santoso", username="budi"):
        self.id = user_id
        self.first_name = first_name
        self.last_name = last_name
        self.username = username


_message_counter = 0


def _next_message_id():
    global _message_counter
    _message_counter += 1
    return _message_counter


class FakeMessage:
    def __init__(self, text, from_user):
        self.text = text
        self.from_user = from_user
        self.chat_id = from_user.id
        self.message_id = _next_message_id()
        self.sent = []

    async def reply_text(self, text, parse_mode=None, reply_markup=None):
        sent_message = FakeMessage(text, self.from_user)
        self.sent.append(
            {
                "text": text,
                "parse_mode": parse_mode,
                "reply_markup": reply_markup,
                "message_id": sent_message.message_id,
            }
        )
        return sent_message


class FakeCallbackQuery:
    def __init__(self, data, from_user, message):
        self.data = data
        self.from_user = from_user
        self.message = message
        self.answered = False
        self.edited = None

    async def answer(self):
        self.answered = True

    async def edit_message_text(self, text, **kwargs):
        self.edited = text
        self.message.sent.append({"text": text, "parse_mode": None, "reply_markup": None})


class FakeUpdate:
    def __init__(self, message=None, callback_query=None):
        self.message = message
        self.callback_query = callback_query


class FakeBot:
    def __init__(self):
        self.sent = []
        self.user_messages = []
        self.deleted = []
        self.documents = []
        self.events = []
        self.fail = False
        self.fail_delete = False

    async def send_message(self, chat_id, text, **kwargs):
        if self.fail:
            raise RuntimeError("channel tidak dapat diakses")
        if chat_id == CHANNEL_ID:
            self.sent.append({"chat_id": chat_id, "text": text})
            self.events.append(("channel", text))
            return types.SimpleNamespace(message_id=_next_message_id())
        sent_message = {
            "chat_id": chat_id,
            "text": text,
            "message_id": _next_message_id(),
            "parse_mode": kwargs.get("parse_mode"),
        }
        self.user_messages.append(sent_message)
        self.events.append(("send_user", sent_message["message_id"], text))
        return types.SimpleNamespace(message_id=sent_message["message_id"])

    async def send_document(self, chat_id, document, caption=None, **kwargs):
        content = document.read() if hasattr(document, "read") else b""
        entry = {
            "chat_id": chat_id,
            "filename": getattr(document, "name", ""),
            "content": content,
            "caption": caption,
        }
        self.documents.append(entry)
        self.events.append(("document", entry["filename"], caption))
        return types.SimpleNamespace(message_id=_next_message_id())

    async def delete_message(self, chat_id, message_id):
        if self.fail_delete:
            raise RuntimeError("pesan tidak dapat dihapus")
        self.deleted.append((chat_id, message_id))
        self.events.append(("delete", message_id))
        return True


class FakeContext:
    def __init__(self):
        self.bot = FakeBot()


# ---------------------------------------------------------------------------
# 4. Helper skenario
# ---------------------------------------------------------------------------
def encrypt_token(plain):
    cipher = AES.new(AES_KEY_BYTES, AES.MODE_GCM, nonce=os.urandom(12))
    ct, tag = cipher.encrypt_and_digest(plain.encode("utf-8"))
    return base64.b64encode(cipher.nonce + ct + tag).decode("ascii")


JAWABAN_NORMAL = {
    "nama": "Budi Santoso",
    "nama_csirt": "CSIRT Dinas Komunikasi Provinsi Contoh",
    "instansi": "Dinas Komunikasi Provinsi Contoh",
    "hp": "081234567890",
    "email": "budi@instansi.go.id",
}


async def isi_data_diri(user, ctx, **overrides):
    """Mengisi data diri bertahap sesuai urutan pertanyaan."""
    answers = {**JAWABAN_NORMAL, **overrides}
    collected = []
    for key in ("nama", "nama_csirt", "instansi", "hp", "email"):
        collected.extend(await send_text(user, answers[key], ctx))
    return collected


async def cmd_start(user, ctx):
    msg = FakeMessage("/start", user)
    await bot.start(FakeUpdate(message=msg), ctx)
    return msg.sent


async def click_button(user, data, ctx):
    msg = FakeMessage("/start", user)
    q = FakeCallbackQuery(data, user, msg)
    await bot.button_handler(FakeUpdate(callback_query=q), ctx)
    return q


async def send_admin_cmd(user, ctx):
    msg = FakeMessage("/admin", user)
    await bot.admin_panel(FakeUpdate(message=msg), ctx)
    return msg.sent


async def click_admin(user, data, ctx):
    msg = FakeMessage("panel admin", user)
    q = FakeCallbackQuery(data, user, msg)
    await bot.admin_callback(FakeUpdate(callback_query=q), ctx)
    return q


async def send_text(user, text, ctx):
    sent, _ = await send_text_track(user, text, ctx)
    return sent


async def send_text_track(user, text, ctx):
    msg = FakeMessage(text, user)
    await bot.handle_data_diri(FakeUpdate(message=msg), ctx)
    return msg.sent, msg.message_id


def user_messages(sent):
    return [m["text"] for m in sent]


results = []


def check(scenario, name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    results.append((scenario, name, condition))
    print(f"[{status}] {scenario} - {name}")
    if not condition and detail:
        print(f"        detail: {detail}")


async def run():
    ctx = FakeContext()

    # ------------------------------------------------------------------
    # S0. Koneksi database utama dan database profil terpisah
    # ------------------------------------------------------------------
    s = "S0 Database terpisah"
    dbs = [c.get("database") for c in connect_calls]
    check(s, "koneksi database utama ke sidatu", "sidatu" in dbs, dbs)
    check(s, "koneksi profil ke database terpisah", PROFILE_DB_NAME in dbs, dbs)
    check(
        s,
        "host/user/password profil memakai konfigurasi PROFILE_DB_*",
        any(
            c.get("database") == PROFILE_DB_NAME
            and c.get("host") == "profil-host"
            and c.get("user") == "profil_user"
            and c.get("password") == "profil-pass"
            for c in connect_calls
        ),
        connect_calls,
    )
    check(
        s,
        "tabel profil dibuat di database terpisah",
        any(
            q.startswith("CREATE TABLE IF NOT EXISTS telegram_user_profiles")
            and db_name == PROFILE_DB_NAME
            for q, _, db_name in executed_queries
        ),
    )

    # ------------------------------------------------------------------
    # S1. /start menampilkan menu baru (Gov-CSIRT, tanpa Validasi TTIS)
    # ------------------------------------------------------------------
    s = "S1 /start"
    user = FakeUser(1001)
    sent = await cmd_start(user, ctx)
    check(s, "balasan sambutan diterima", len(sent) == 1, sent)
    check(s, "menyebut Gov-CSIRT", "Gov-CSIRT" in sent[0]["text"], sent[0]["text"])
    check(
        s,
        "sambutan singkat terima kasih + pilih layanan",
        sent[0]["text"] == "Terima kasih telah menghubungi Gov-CSIRT.\n\nSilakan pilih layanan yang Anda butuhkan:",
        sent[0]["text"],
    )
    kb = sent[0]["reply_markup"].inline_keyboard
    check(
        s,
        "tombol pertama Permintaan Password Notifikasi",
        kb[0][0].text == "Permintaan Password Notifikasi"
        and kb[0][0].callback_data == "password_request",
    )
    check(s, "tombol kedua tautan hotline @GovCSIRT_ID", kb[1][0].url == "https://t.me/GovCSIRT_ID", kb[1][0].url)
    all_buttons = [b.text for row in kb for b in row]
    check(s, "tidak ada menu Validasi TTIS", all("TTIS" not in t for t in all_buttons), all_buttons)

    # ------------------------------------------------------------------
    # S1b. Pesan teks apa pun tanpa /start -> sambutan + menu
    # ------------------------------------------------------------------
    s = "S1b Teks bebas tanpa /start"
    user_welcome = FakeUser(2001, first_name="Tamu", last_name="", username="tamu")
    sent = await send_text(user_welcome, "halo gov-csirt", ctx)
    texts = user_messages(sent)
    check(
        s,
        "langsung dibalas terima kasih telah menghubungi Gov-CSIRT",
        bool(texts) and "Terima kasih telah menghubungi Gov-CSIRT." in texts[0],
        texts,
    )
    check(
        s,
        "langsung menampilkan menu pilihan layanan singkat",
        bool(sent)
        and sent[0]["reply_markup"] is not None
        and len(sent[0]["reply_markup"].inline_keyboard) == 2,
        sent,
    )

    # ------------------------------------------------------------------
    # S2. Klik Permintaan Password Notifikasi
    # ------------------------------------------------------------------
    s = "S2 Klik menu"
    q = await click_button(user, "password_request", ctx)
    q_menu_id = q.message.message_id
    check(s, "callback di-answer", q.answered)
    check(
        s,
        "pesan edit menyebut Gov-CSIRT",
        q.edited and "Gov-CSIRT" in q.edited and "Id-SIRTII" not in q.edited,
        q.edited,
    )
    check(
        s,
        "pertanyaan pertama: tulis nama lengkap",
        q.message.sent[-1]["text"] == "Silakan tulis nama lengkap Anda:",
        q.message.sent[-1]["text"],
    )
    check(s, "status user awaiting_data", bot.user_data_status.get(1001) == "awaiting_data")
    check(s, "step awal = 0", bot.user_data_step.get(1001) == 0)
    q_first_id = q.message.sent[-1]["message_id"]

    # ------------------------------------------------------------------
    # S3. Data diri ditanyakan satu per satu + validasi HP & email
    # ------------------------------------------------------------------
    s = "S3 Data diri bertahap"
    ctx.bot.deleted.clear()

    sent, mid_nama = await send_text_track(user, "Budi Santoso", ctx)
    texts = user_messages(sent)
    check(s, "setelah nama muncul pertanyaan Nama CSIRT", texts == ["Silakan tulis nama CSIRT Anda:"], texts)
    check(s, "bubble jawaban nama dihapus", (user.id, mid_nama) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan nama (pertama) dihapus", (user.id, q_first_id) in ctx.bot.deleted, ctx.bot.deleted)
    q_csirt_id = sent[-1]["message_id"]
    check(s, "nama tersimpan di cache", bot.user_data_cache[1001].get("nama") == "Budi Santoso")

    sent, mid_csirt = await send_text_track(user, "CSIRT Dinas Komunikasi Provinsi Contoh", ctx)
    texts = user_messages(sent)
    check(s, "setelah Nama CSIRT muncul pertanyaan asal instansi", texts == ["Silakan tulis asal instansi Anda:"], texts)
    check(s, "bubble jawaban Nama CSIRT dihapus", (user.id, mid_csirt) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan Nama CSIRT dihapus", (user.id, q_csirt_id) in ctx.bot.deleted, ctx.bot.deleted)
    q_instansi_id = sent[-1]["message_id"]
    check(s, "nama CSIRT tersimpan di cache", bot.user_data_cache[1001].get("nama_csirt") == "CSIRT Dinas Komunikasi Provinsi Contoh")

    sent, mid_instansi = await send_text_track(user, "Dinas Komunikasi Provinsi Contoh", ctx)
    texts = user_messages(sent)
    check(s, "setelah instansi muncul pertanyaan No. HP", texts == ["Silakan tulis nomor HP Anda (contoh: 081234567890):"], texts)
    check(s, "bubble jawaban instansi dihapus", (user.id, mid_instansi) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan instansi dihapus", (user.id, q_instansi_id) in ctx.bot.deleted, ctx.bot.deleted)
    q_hp_id = sent[-1]["message_id"]

    sent, mid_hp_invalid = await send_text_track(user, "0812", ctx)
    texts = user_messages(sent)
    check(s, "No. HP tidak valid ditolak dan ditanya ulang", any("Format nomor HP tidak sesuai" in t and "nomor hp" in t.lower() for t in texts), texts)
    check(s, "bubble jawaban HP tidak valid juga dihapus", (user.id, mid_hp_invalid) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan HP sebelumnya dihapus", (user.id, q_hp_id) in ctx.bot.deleted, ctx.bot.deleted)
    q_hp_retry_id = sent[-1]["message_id"]
    check(s, "No. HP tidak valid tidak disimpan", "hp" not in bot.user_data_cache[1001])

    sent, mid_hp = await send_text_track(user, "081234567890", ctx)
    texts = user_messages(sent)
    check(s, "setelah No. HP valid muncul pertanyaan email", texts == ["Silakan tulis email Anda:"], texts)
    check(s, "bubble jawaban HP dihapus", (user.id, mid_hp) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan ulang HP dihapus", (user.id, q_hp_retry_id) in ctx.bot.deleted, ctx.bot.deleted)
    q_email_id = sent[-1]["message_id"]
    check(s, "No. HP tersimpan di cache", bot.user_data_cache[1001].get("hp") == "081234567890")

    sent, mid_email_invalid = await send_text_track(user, "bukan-email", ctx)
    texts = user_messages(sent)
    check(s, "email tidak valid ditolak dan ditanya ulang", any("Format email tidak sesuai" in t for t in texts), texts)
    check(s, "bubble jawaban email tidak valid dihapus", (user.id, mid_email_invalid) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan email dihapus", (user.id, q_email_id) in ctx.bot.deleted, ctx.bot.deleted)
    q_email_retry_id = sent[-1]["message_id"]
    check(s, "email tidak valid tidak disimpan", "email" not in bot.user_data_cache[1001])

    # ------------------------------------------------------------------
    # S4. Data diri selesai -> recap dalam satu bubble + minta token
    # ------------------------------------------------------------------
    s = "S4 Data diri selesai"
    sent, mid_email = await send_text_track(user, "budi@instansi.go.id", ctx)
    texts = user_messages(sent)
    check(s, "bubble jawaban email dihapus", (user.id, mid_email) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "bubble pertanyaan email ulang dihapus", (user.id, q_email_retry_id) in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "recap dikirim dalam tepat satu bubble", len(texts) == 1, texts)
    recap = texts[0] if texts else ""
    check(s, "recap memuat semua field data diri", all(v in recap for v in JAWABAN_NORMAL.values()), recap)
    check(s, "recap memuat label Nama CSIRT", "b. Nama CSIRT: CSIRT Dinas Komunikasi Provinsi Contoh" in recap, recap)
    check(s, "recap diikuti permintaan token", recap.rstrip().endswith("Silakan masukkan Token Notifikasi"), recap)
    recap_id = sent[-1]["message_id"]
    check(s, "recap tidak ikut dihapus", (user.id, recap_id) not in ctx.bot.deleted, ctx.bot.deleted)
    check(s, "status awaiting_no_notif", bot.user_data_status.get(1001) == "awaiting_no_notif")
    check(s, "semua field tersimpan", bot.user_data_cache[1001] == JAWABAN_NORMAL, bot.user_data_cache[1001])
    check(
        s,
        "profil data diri tersimpan di DB terikat telegram_user_id",
        DB.profiles.get(1001) == JAWABAN_NORMAL,
        DB.profiles,
    )
    check(
        s,
        "penyimpanan profil lewat koneksi DB profil terpisah",
        any(
            q.startswith("INSERT INTO telegram_user_profiles")
            and db_name == PROFILE_DB_NAME
            for q, _, db_name in executed_queries
        ),
    )
    check(
        s,
        "tidak ada query telegram_user_profiles yang lewat DB sidatu",
        all(
            db_name == PROFILE_DB_NAME
            for q, _, db_name in executed_queries
            if "telegram_user_profiles" in q
        ),
    )

    # ------------------------------------------------------------------
    # S5. Token bukan base64
    # ------------------------------------------------------------------
    s = "S5 Token tidak valid (base64)"
    ctx.bot.deleted.clear()
    sent, mid_token = await send_text_track(user, "abc", ctx)
    texts = user_messages(sent)
    check(s, "pesan token tidak valid + sisa percobaan", any("tidak valid" in t and "2 percobaan lagi" in t for t in texts), texts)
    check(s, "attempts user = 1", bot.user_attempts[1001]["attempts"] == 1)
    check(s, "bubble token tidak ikut dihapus", (user.id, mid_token) not in ctx.bot.deleted, ctx.bot.deleted)

    # ------------------------------------------------------------------
    # S6. Token valid, notifikasi belum direspon (respon 0 -> 1)
    # ------------------------------------------------------------------
    s = "S6 Token valid respon 0"
    DB.reset(keep_profiles=True)
    ctx.bot.sent.clear()
    token = encrypt_token("NOTIF-001")
    sent, mid_valid_token = await send_text_track(user, token, ctx)
    texts = user_messages(sent)
    pw_msgs = [m for m in sent if m["parse_mode"] == "MarkdownV2"]
    check(s, "password terkirim dengan spoiler", bool(pw_msgs) and "||P@ss\\!2026||" in pw_msgs[0]["text"], texts)
    check(
        s,
        "ucapan terima kasih memakai nama layanan Gov-CSIRT",
        any(
            "Terima kasih telah menggunakan layanan Gov-CSIRT." in t
            for t in texts
        )
        and all(
            "layanan permintaan password notifikasi Gov-CSIRT" not in t
            for t in texts
        ),
        texts,
    )
    check(
        s,
        "memberi tahu riwayat akan hilang sesuai jeda cleanup",
        any("Riwayat chat ini akan dihapus otomatis dalam" in t and t.endswith("detik.") for t in texts)
        and any("Riwayat chat ini akan dihapus otomatis dalam 0.05 detik." in t for t in texts),
        texts,
    )
    check(s, "respon di-update 0 -> 1", DB.notifikasi["NOTIF-001"]["respon"] == 1)
    check(s, "jam_respon terisi", "jam_respon" in DB.notifikasi["NOTIF-001"])
    check(s, "akseslog tercatat 1 baris", len(DB.akseslog) == 1, DB.akseslog)
    if DB.akseslog:
        log = DB.akseslog[0]
        check(s, "akseslog memuat no_notif & user_id", "NOTIF-001" in log["keterangan"] and "1001" in log["keterangan"], log)
        check(s, "akseslog memakai kolom yang sama", log["user_ip"] == "Telegram" and log["username"] == "bot", log)
    check(s, "log permintaan tercatat di DB profil", len(DB.log_permintaan) == 1, DB.log_permintaan)
    if DB.log_permintaan:
        lp = DB.log_permintaan[0]
        check(
            s,
            "isi log profil lengkap",
            lp["no_notif"] == "NOTIF-001"
            and lp["telegram_user_id"] == 1001
            and lp["nama"] == "Budi Santoso"
            and lp["instansi"] == "Dinas Komunikasi Provinsi Contoh"
            and lp["jenis_notifikasi"] == "Anomali Trafik"
            and lp["respon_awal"] == 0
            and lp["respon_akhir"] == 1
            and "respon diubah 0 menjadi 1" in lp["keterangan"],
            lp,
        )
    check(s, "data diteruskan ke channel", len(ctx.bot.sent) == 1 and ctx.bot.sent[0]["chat_id"] == CHANNEL_ID, ctx.bot.sent)
    if ctx.bot.sent:
        fwd = ctx.bot.sent[0]["text"]
        check(
            s,
            "isi forward lengkap dengan Nama CSIRT",
            "[PERMINTAAN PASSWORD]" in fwd
            and "NOTIF-001" in fwd
            and "Anomali Trafik" in fwd
            and "User ID: 1001" in fwd
            and "a. Nama lengkap: Budi Santoso" in fwd
            and "b. Nama CSIRT: CSIRT Dinas Komunikasi Provinsi Contoh" in fwd
            and "c. Asal instansi: Dinas Komunikasi Provinsi Contoh" in fwd
            and "d. No. HP: 081234567890" in fwd
            and "e. Email: budi@instansi.go.id" in fwd,
            fwd,
        )
        check(s, "isi forward tanpa Jabatan / f. Hal", "Jabatan" not in fwd and "Hal:" not in fwd, fwd)
    check(s, "status sesi dibersihkan", 1001 not in bot.user_data_status and 1001 not in bot.user_data_cache)

    # Riwayat chat dihapus setelah jeda cleanup (di test: 0.05 detik)
    await asyncio.sleep(0.2)
    check(
        s,
        "riwayat chat dihapus setelah jeda",
        all(
            (user.id, mid) in ctx.bot.deleted
            for mid in (
                q_menu_id,
                recap_id,
                mid_token,
                mid_valid_token,
                pw_msgs[0]["message_id"],
            )
        ),
        ctx.bot.deleted,
    )
    check(s, "antrean cleanup riwayat user dibersihkan", 1001 not in bot.user_history_message_ids)
    if pw_msgs:
        thanks_msgs = [
            m for m in sent
            if "Terima kasih telah menggunakan layanan Gov-CSIRT." in m["text"]
        ]
        check(
            s,
            "bubble terima kasih ikut dihapus",
            bool(thanks_msgs) and (user.id, thanks_msgs[0]["message_id"]) in ctx.bot.deleted,
            ctx.bot.deleted,
        )
    check(s, "data ke channel tidak ikut terhapus", len(ctx.bot.sent) == 1)

    # ------------------------------------------------------------------
    # S7. Permintaan ulang: data diri dipakai ulang, respon 1 tetap
    # ------------------------------------------------------------------
    s = "S7 Profil tersimpan dipakai ulang"
    q7 = await click_button(user, "password_request", ctx)
    recap7_msgs = [m["text"] for m in q7.message.sent]
    check(
        s,
        "tidak menanyakan data diri lagi",
        not any("Silakan tulis" in t for t in recap7_msgs),
        recap7_msgs,
    )
    check(
        s,
        "recap data diri tersimpan dikirim langsung",
        any(
            "Data diri Anda sudah tercatat pada sistem Gov-CSIRT." in t
            and all(v in t for v in JAWABAN_NORMAL.values())
            and t.rstrip().endswith("Silakan masukkan Token Notifikasi")
            for t in recap7_msgs
        ),
        recap7_msgs,
    )
    check(s, "status langsung awaiting_no_notif", bot.user_data_status.get(1001) == "awaiting_no_notif")
    check(s, "cache dimuat dari profil DB", bot.user_data_cache.get(1001) == JAWABAN_NORMAL, bot.user_data_cache.get(1001))

    before_logs = len(DB.akseslog)
    ctx.bot.sent.clear()
    ctx.bot.user_messages.clear()
    ev_start = len(ctx.bot.events)
    sent = await send_text(user, token, ctx)
    texts = user_messages(sent)
    check(s, "password tetap dikirim", any("||P@ss\\!2026||" in t for t in texts), texts)
    check(s, "respon tetap 1", DB.notifikasi["NOTIF-001"]["respon"] == 1)
    check(s, "tidak ada akseslog baru", len(DB.akseslog) == before_logs, DB.akseslog)
    idx_thanks = next((i for i, t in enumerate(texts) if "Terima kasih telah menggunakan layanan Gov-CSIRT." in t), None)
    check(
        s,
        "pesan terima kasih + info riwayat chat otomatis dikirim",
        idx_thanks is not None
        and "Riwayat chat ini akan dihapus otomatis dalam 0.05 detik." in texts[idx_thanks],
        texts,
    )
    check(
        s,
        "SKM tidak dikirim sebelum riwayat dihapus",
        all("Survei" not in t for t in texts),
        texts,
    )
    check(s, "forward ke channel tetap dikirim", len(ctx.bot.sent) == 1)
    thanks_msgs_s7 = [m for m in sent if "Terima kasih telah menggunakan layanan Gov-CSIRT." in m["text"]]
    await asyncio.sleep(0.2)
    check(
        s,
        "bubble terima kasih S7 ikut terhapus",
        bool(thanks_msgs_s7) and (user.id, thanks_msgs_s7[0]["message_id"]) in ctx.bot.deleted,
        ctx.bot.deleted,
    )
    check(
        s,
        "SKM tidak dikirim setelah cleanup (KIRIM_SKM=0)",
        len(ctx.bot.user_messages) == 0,
        ctx.bot.user_messages,
    )
    new_events = ctx.bot.events[ev_start:]
    check(
        s,
        "tidak ada event pengiriman SKM",
        not any(
            e[0] == "send_user" and "Survei" in e[2]
            for e in new_events
        ),
        new_events,
    )

    # ------------------------------------------------------------------
    # S8. Bypass BSSN: email @bssn.go.id dengan id_sh 2476 (respon 7 -> 8)
    # ------------------------------------------------------------------
    s = "S8 Bypass BSSN"
    DB.reset()
    ctx.bot.sent.clear()
    user_bssn = FakeUser(1002, first_name="Siti", last_name="Aminah", username="siti")
    await click_button(user_bssn, "password_request", ctx)
    await isi_data_diri(user_bssn, ctx, nama="Siti Aminah", nama_csirt="CSIRT BSSN", instansi="BSSN", email="siti@bssn.go.id")
    sent = await send_text(user_bssn, encrypt_token("NOTIF-003"), ctx)
    texts = user_messages(sent)
    check(s, "password dikirim", any("||BssnPass99||" in t for t in texts), texts)
    check(s, "respon 7 -> 8", DB.notifikasi["NOTIF-003"]["respon"] == 8)
    check(s, "akseslog tercatat", len(DB.akseslog) == 1, DB.akseslog)
    check(s, "tanpa pesan survei di jalur update", all("Survei" not in t for t in texts), texts)

    # ------------------------------------------------------------------
    # S9. BSSN tanpa bypass: id_sh 999 (respon 0 tidak berubah)
    # ------------------------------------------------------------------
    s = "S9 BSSN non-bypass"
    ctx.bot.sent.clear()
    ctx.bot.user_messages.clear()
    user_bssn2 = FakeUser(1003, first_name="Andi", last_name="", username="andi")
    await click_button(user_bssn2, "password_request", ctx)
    await isi_data_diri(user_bssn2, ctx, nama="Andi", nama_csirt="CSIRT BSSN", instansi="BSSN", email="andi@bssn.go.id")
    before_logs = len(DB.akseslog)
    sent = await send_text(user_bssn2, encrypt_token("NOTIF-004"), ctx)
    texts = user_messages(sent)
    check(s, "password dikirim", any("||BssnNoBypass||" in t for t in texts), texts)
    check(s, "respon tetap 0", DB.notifikasi["NOTIF-004"]["respon"] == 0)
    check(s, "tidak ada akseslog baru", len(DB.akseslog) == before_logs, DB.akseslog)
    check(s, "survei tidak dikirim", all("Survei" not in t for t in texts), texts)
    await asyncio.sleep(0.2)
    check(s, "SKM tidak dikirim setelah cleanup (KIRIM_SKM=0)", len(ctx.bot.user_messages) == 0, ctx.bot.user_messages)

    # ------------------------------------------------------------------
    # S10. User dikecualikan (EXCLUDED_USERS=777)
    # ------------------------------------------------------------------
    s = "S10 User dikecualikan"
    ctx.bot.sent.clear()
    ctx.bot.user_messages.clear()
    user_ex = FakeUser(777)
    await click_button(user_ex, "password_request", ctx)
    await isi_data_diri(user_ex, ctx)
    before_logs = len(DB.akseslog)
    sent = await send_text(user_ex, encrypt_token("NOTIF-005"), ctx)
    texts = user_messages(sent)
    check(s, "password dikirim", any("||ExcludedPass||" in t for t in texts), texts)
    check(s, "respon tetap 6 (tidak di-update)", DB.notifikasi["NOTIF-005"]["respon"] == 6)
    check(s, "tidak ada akseslog baru", len(DB.akseslog) == before_logs, DB.akseslog)
    check(s, "survei tidak dikirim", all("Survei" not in t for t in texts), texts)
    await asyncio.sleep(0.2)
    check(s, "SKM tidak dikirim setelah cleanup (KIRIM_SKM=0)", len(ctx.bot.user_messages) == 0, ctx.bot.user_messages)

    # ------------------------------------------------------------------
    # S11. Token valid tapi no_notif tidak ada di DB
    # ------------------------------------------------------------------
    s = "S11 Token tidak terdaftar"
    ctx.bot.sent.clear()
    user_nf = FakeUser(1004)
    await click_button(user_nf, "password_request", ctx)
    await isi_data_diri(user_nf, ctx)
    sent = await send_text(user_nf, encrypt_token("NOTIF-TIDAK-ADA"), ctx)
    texts = user_messages(sent)
    check(s, "pesan token tidak valid", any("Token yang anda inputkan tidak valid." in t for t in texts), texts)
    check(s, "ucapan terima kasih", any("Terima kasih telah menghubungi Gov-CSIRT." in t for t in texts), texts)
    check(s, "tidak ada password dikirim", all("MarkdownV2" != m["parse_mode"] for m in sent))
    check(s, "tidak ada forward ke channel", len(ctx.bot.sent) == 0, ctx.bot.sent)

    # ------------------------------------------------------------------
    # S12. Tiga kali gagal -> sesi dihentikan
    # ------------------------------------------------------------------
    s = "S12 Batas 3 percobaan"
    user_att = FakeUser(1005)
    await click_button(user_att, "password_request", ctx)
    await isi_data_diri(user_att, ctx)
    for expected_remaining in (2, 1, 0):
        sent = await send_text(user_att, "abc", ctx)
        texts = user_messages(sent)
        check(s, f"pesan sisa percobaan {expected_remaining}", any(f"{expected_remaining} percobaan lagi" in t for t in texts), texts)
    check(s, "attempts = 3", bot.user_attempts[1005]["attempts"] == 3)
    sent = await send_text(user_att, "abc", ctx)
    texts = user_messages(sent)
    check(s, "sesi dihentikan", any("Sesi Anda telah dihentikan" in t for t in texts), texts)
    check(s, "attempts direset ke 0", bot.user_attempts[1005]["attempts"] == 0)
    check(s, "status & cache dihapus", 1005 not in bot.user_data_status and 1005 not in bot.user_data_cache)
    sent = await send_text(user_att, "pesan apa saja", ctx)
    check(
        s,
        "diarahkan ke sambutan + menu layanan",
        any("Terima kasih telah menghubungi Gov-CSIRT." in t for t in user_messages(sent))
        and sent[0]["reply_markup"] is not None,
    )

    # ------------------------------------------------------------------
    # S13. Channel gagal -> bot tetap membalas user & update DB tersimpan
    # ------------------------------------------------------------------
    s = "S13 Channel gagal"
    DB.reset()
    ctx.bot.sent.clear()
    ctx.bot.fail = True
    user_cf = FakeUser(1006)
    await click_button(user_cf, "password_request", ctx)
    await isi_data_diri(user_cf, ctx)
    try:
        sent = await send_text(user_cf, encrypt_token("NOTIF-006"), ctx)
        error = None
    except Exception as exc:  # noqa: BLE001
        sent, error = [], exc
    texts = user_messages(sent)
    check(s, "tidak ada exception ke user", error is None, repr(error))
    check(s, "password tetap dikirim", any("||ChannelFail1||" in t for t in texts), texts)
    check(s, "respon 6 -> 1 tetap tersimpan", DB.notifikasi["NOTIF-006"]["respon"] == 1)
    check(s, "akseslog tetap tercatat", len(DB.akseslog) == 1, DB.akseslog)
    ctx.bot.fail = False

    # ------------------------------------------------------------------
    # S14. /start di tengah pengisian mereset sesi
    # ------------------------------------------------------------------
    s = "S14 /start reset sesi"
    user_r = FakeUser(1007)
    await cmd_start(user_r, ctx)
    await click_button(user_r, "password_request", ctx)
    await send_text(user_r, "Nama Sementara", ctx)
    check(
        s,
        "sesi berjalan setengah jalan",
        bot.user_data_status.get(1007) == "awaiting_data"
        and bot.user_data_cache[1007].get("nama") == "Nama Sementara",
    )
    await cmd_start(user_r, ctx)
    check(
        s,
        "state data diri dihapus setelah /start",
        1007 not in bot.user_data_status
        and 1007 not in bot.user_data_cache
        and 1007 not in bot.user_data_step,
    )
    sent = await send_text(user_r, "teks apa saja", ctx)
    check(
        s,
        "input berikutnya langsung dibalas sambutan + menu",
        any("Terima kasih telah menghubungi Gov-CSIRT." in t for t in user_messages(sent))
        and sent[0]["reply_markup"] is not None,
    )

    # ------------------------------------------------------------------
    # S15. Gagal menghapus bubble tidak menghentikan alur
    # ------------------------------------------------------------------
    s = "S15 Gagal hapus tetap lanjut"
    user_fd = FakeUser(1008)
    await cmd_start(user_fd, ctx)
    await click_button(user_fd, "password_request", ctx)
    ctx.bot.fail_delete = True
    sent = await send_text(user_fd, "Nama Gagal Hapus", ctx)
    texts = user_messages(sent)
    check(s, "alur tetap lanjut ke pertanyaan Nama CSIRT", texts == ["Silakan tulis nama CSIRT Anda:"], texts)
    ctx.bot.fail_delete = False

    # ------------------------------------------------------------------
    # S16. KIRIM_SKM=1 mengaktifkan kembali SKM (teks & spoiler)
    # ------------------------------------------------------------------
    s = "S16 KIRIM_SKM=1 mengaktifkan SKM"
    bot.SEND_SKM = True
    ctx.bot.sent.clear()
    ctx.bot.user_messages.clear()
    user_skm = FakeUser(1010)
    await click_button(user_skm, "password_request", ctx)
    await isi_data_diri(user_skm, ctx)
    sent = await send_text(user_skm, encrypt_token("NOTIF-002"), ctx)
    texts = user_messages(sent)
    check(s, "password dikirim", any("||Rahasia\\#7||" in t for t in texts), texts)
    check(s, "SKM belum dikirim sebelum cleanup", all("Survei" not in t for t in texts), texts)
    await asyncio.sleep(0.2)
    skm_records = [
        m for m in ctx.bot.user_messages if "Survei Layanan Gov-CSIRT" in m["text"]
    ]
    survey_raw = skm_records[0]["text"] if skm_records else ""
    check(s, "SKM dikirim setelah cleanup saat diaktifkan", len(skm_records) == 1, ctx.bot.user_messages)
    check(
        s,
        "SKM memakai nama Survei Layanan Gov-CSIRT + Tahun Anggaran 2027",
        bool(survey_raw)
        and "Survei Layanan Gov-CSIRT" in survey_raw
        and "Tahun Anggaran 2027" in survey_raw
        and "Tahun Anggaran 2025" not in survey_raw
        and "Kesesuaian Hasil Deteksi Ancaman" not in survey_raw,
        survey_raw,
    )
    check(
        s,
        "SKM memakai hotline Gov-CSIRT, tanpa Pusat Kontak Siber",
        "hotline Gov-CSIRT" in survey_raw and "Pusat Kontak Siber" not in survey_raw,
        survey_raw,
    )
    check(
        s,
        "SKM dibungkus spoiler HTML",
        bool(skm_records)
        and survey_raw.startswith("<tg-spoiler>")
        and survey_raw.endswith("</tg-spoiler>")
        and skm_records[0].get("parse_mode") == "HTML",
        skm_records,
    )
    check(
        s,
        "SKM dihapus otomatis setelah jeda yang sama",
        bool(skm_records)
        and (user_skm.id, skm_records[0]["message_id"]) in ctx.bot.deleted,
        ctx.bot.deleted,
    )
    bot.SEND_SKM = False

    # ------------------------------------------------------------------
    # S17. Panel admin: akses khusus + ringkasan status
    # ------------------------------------------------------------------
    s = "S17 Panel admin akses & ringkasan"
    DB.reset()
    today = date.today()
    today_dt = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    yesterday_dt = today_dt - timedelta(days=1)

    DB.notifikasi["NOTIF-001"]["respon"] = 1
    DB.notifikasi["NOTIF-001"]["jam_respon"] = today_dt
    DB.notifikasi["NOTIF-002"]["respon"] = 0
    DB.notifikasi["NOTIF-003"]["respon"] = 7
    DB.notifikasi["NOTIF-004"]["respon"] = 0
    DB.notifikasi["NOTIF-005"]["respon"] = 1
    DB.notifikasi["NOTIF-005"]["jam_respon"] = yesterday_dt
    DB.notifikasi["NOTIF-006"]["respon"] = 6
    DB.profiles = {
        111: {
            "nama": "Rakha Admin",
            "nama_csirt": "CSIRT Setneg",
            "instansi": "Instansi Alpha",
            "hp": "081200000001",
            "email": "rakha@alpha.go.id",
        },
        222: {
            "nama": "Siti Beta",
            "nama_csirt": "CSIRT Beta",
            "instansi": "Instansi Beta",
            "hp": "081200000002",
            "email": "siti@beta.go.id",
        },
    }
    DB.akseslog = []
    DB.log_permintaan = [
        {
            "id": 1,
            "waktu": today_dt,
            "telegram_user_id": 111,
            "nama": "Rakha Admin",
            "nama_csirt": "CSIRT Setneg",
            "instansi": "Instansi Alpha",
            "email": "rakha@alpha.go.id",
            "no_notif": "NOTIF-001",
            "jenis_notifikasi": "Anomali Trafik",
            "respon_awal": 0,
            "respon_akhir": 1,
            "keterangan": "respon diubah 0 menjadi 1",
        },
        {
            "id": 2,
            "waktu": today_dt.replace(hour=10),
            "telegram_user_id": 222,
            "nama": "Siti Beta",
            "nama_csirt": "CSIRT Beta",
            "instansi": "Instansi Beta",
            "email": "siti@beta.go.id",
            "no_notif": "NOTIF-005",
            "jenis_notifikasi": "Malware",
            "respon_awal": 6,
            "respon_akhir": 1,
            "keterangan": "respon diubah 6 menjadi 1",
        },
        {
            "id": 3,
            "waktu": yesterday_dt,
            "telegram_user_id": 222,
            "nama": "Siti Beta",
            "nama_csirt": "CSIRT Beta",
            "instansi": "Instansi Beta",
            "email": "siti@beta.go.id",
            "no_notif": "NOTIF-002",
            "jenis_notifikasi": "Malware",
            "respon_awal": 0,
            "respon_akhir": 1,
            "keterangan": "respon diubah 0 menjadi 1",
        },
    ]
    admin_id = 6158960003
    admin_user = FakeUser(admin_id, first_name="Admin", last_name="Gov-CSIRT", username="admin")
    non_admin = FakeUser(5555, first_name="Tamu", last_name="", username="tamu")

    sent = await send_admin_cmd(non_admin, ctx)
    check(
        s,
        "non-admin ditolak membuka panel",
        len(sent) == 1
        and "Akses ditolak" in sent[0]["text"]
        and "Total notifikasi" not in sent[0]["text"],
        sent,
    )

    sent = await send_admin_cmd(admin_user, ctx)
    panel_text = sent[0]["text"] if sent else ""
    check(s, "admin ID 6158960003 bisa membuka panel", "Panel Admin Gov-CSIRT" in panel_text, panel_text)
    check(s, "total notifikasi = 6", "Total notifikasi: 6" in panel_text, panel_text)
    check(s, "sudah diminta password (diakses) = 2", "Sudah diminta password (diakses): 2" in panel_text, panel_text)
    check(s, "belum diminta password = 4", "Belum diminta password: 4" in panel_text, panel_text)
    check(s, "diakses hari ini = 1", "Password sudah diakses hari ini: 1" in panel_text, panel_text)
    check(s, "belum diakses ditampilkan", "Password belum diakses: 4" in panel_text, panel_text)
    check(s, "aktivitas permintaan hari ini = 2", "Aktivitas permintaan tercatat hari ini: 2" in panel_text, panel_text)
    check(s, "instansi dengan permintaan ditampilkan", "Instansi Alpha" in panel_text and "Instansi Beta" in panel_text, panel_text)
    kb_admin = sent[0]["reply_markup"].inline_keyboard
    callbacks = [b.callback_data for row in kb_admin for b in row]
    check(
        s,
        "tombol panel lengkap (refresh, instansi, export log, export notifikasi)",
        callbacks == [
            "admin_summary",
            "admin_instansi",
            "admin_export_log",
            "admin_export_notif",
        ],
        callbacks,
    )

    # ------------------------------------------------------------------
    # S18. Panel admin: rekap per instansi
    # ------------------------------------------------------------------
    s = "S18 Panel admin per instansi"
    q = await click_admin(admin_user, "admin_instansi", ctx)
    inst_text = q.edited or ""
    check(
        s,
        "Instansi Alpha: 1 permintaan, 1 notifikasi, 1 pengguna, hari ini 1",
        "Instansi Alpha — total 1 permintaan | 1 notifikasi | 1 pengguna | hari ini 1" in inst_text,
        inst_text,
    )
    check(
        s,
        "Instansi Beta: 2 permintaan, 2 notifikasi, 1 pengguna, hari ini 1",
        "Instansi Beta — total 2 permintaan | 2 notifikasi | 1 pengguna | hari ini 1" in inst_text,
        inst_text,
    )

    # ------------------------------------------------------------------
    # S19. Panel admin: export log CSV
    # ------------------------------------------------------------------
    s = "S19 Export log CSV"
    ctx.bot.documents.clear()
    await click_admin(admin_user, "admin_export_log", ctx)
    log_docs = list(ctx.bot.documents)
    log_doc = log_docs[-1] if log_docs else {}
    check(s, "dokumen log dikirim", len(log_docs) == 1 and log_doc.get("chat_id") == admin_id, log_docs)
    check(
        s,
        "nama file log benar",
        log_doc.get("filename", "").startswith("akseslog_govcsirt_")
        and log_doc.get("filename", "").endswith(".csv"),
        log_doc.get("filename"),
    )
    log_rows = list(csv.reader(io.StringIO(log_doc.get("content", b"").decode("utf-8"))))
    check(s, "header CSV log lengkap", log_rows and "telegram_user_id" in log_rows[0] and "instansi" in log_rows[0] and "status_notifikasi" in log_rows[0], log_rows[:1])
    check(s, "3 baris data log", len(log_rows) == 4, log_rows)
    data_log = {row[5]: row for row in log_rows[1:] if len(row) > 5}
    row_001 = data_log.get("NOTIF-001", [])
    check(
        s,
        "baris NOTIF-001 memuat pemohon & instansi",
        len(row_001) > 13
        and row_001[6] == "111"
        and row_001[7] == "Rakha Admin"
        and row_001[9] == "Instansi Alpha"
        and row_001[13] == "Sudah diakses",
        row_001,
    )
    check(s, "CSV log tidak memuat password", b"P@ss!2026" not in log_doc.get("content", b"") and "password" not in (log_doc.get("content", b"").decode("utf-8").lower()), log_doc.get("content", b"")[:200])
    check(s, "caption export log menyebut 3 baris", "3 baris" in (log_doc.get("caption") or ""), log_doc.get("caption"))

    # ------------------------------------------------------------------
    # S20. Panel admin: export status notifikasi CSV
    # ------------------------------------------------------------------
    s = "S20 Export notifikasi CSV"
    ctx.bot.documents.clear()
    await click_admin(admin_user, "admin_export_notif", ctx)
    notif_docs = list(ctx.bot.documents)
    notif_doc = notif_docs[-1] if notif_docs else {}
    check(s, "dokumen notifikasi dikirim", len(notif_docs) == 1, notif_docs)
    check(
        s,
        "nama file notifikasi benar",
        notif_doc.get("filename", "").startswith("notifikasi_govcsirt_")
        and notif_doc.get("filename", "").endswith(".csv"),
        notif_doc.get("filename"),
    )
    notif_rows = list(csv.reader(io.StringIO(notif_doc.get("content", b"").decode("utf-8"))))
    check(s, "header CSV notifikasi benar", notif_rows and notif_rows[0][:3] == ["no_notif", "status", "respon"], notif_rows[:1])
    check(s, "6 baris data notifikasi", len(notif_rows) == 7, notif_rows)
    by_no = {row[0]: row for row in notif_rows[1:] if row}
    check(
        s,
        "NOTIF-001 Sudah diakses + pemohon Instansi Alpha",
        by_no.get("NOTIF-001", [""] * 9)[1:2] == ["Sudah diakses"]
        and by_no.get("NOTIF-001", [""] * 9)[8] == "Instansi Alpha",
        by_no.get("NOTIF-001"),
    )
    check(
        s,
        "NOTIF-004 Belum diakses",
        by_no.get("NOTIF-004", [""] * 9)[1:2] == ["Belum diakses"],
        by_no.get("NOTIF-004"),
    )
    check(s, "CSV notifikasi tidak memuat password", b"Rahasia#7" not in notif_doc.get("content", b"") and "password" not in (notif_doc.get("content", b"").decode("utf-8").lower()), notif_doc.get("content", b"")[:200])

    # ------------------------------------------------------------------
    # S21. Non-admin tidak bisa memakai callback admin / export
    # ------------------------------------------------------------------
    s = "S21 Non-admin ditolak di callback"
    ctx.bot.documents.clear()
    q = await click_admin(non_admin, "admin_export_log", ctx)
    denied = q.message.sent[-1]["text"] if q.message.sent else ""
    check(s, "callback non-admin ditolak", "Akses ditolak" in denied, q.message.sent)
    check(s, "tidak ada dokumen dikirim ke non-admin", len(ctx.bot.documents) == 0, ctx.bot.documents)
    check(s, "callback non-admin tidak mengedit panel", q.edited is None, q.edited)

    # ------------------------------------------------------------------
    # S22. Auto-create database & tabel saat belum ada
    # ------------------------------------------------------------------
    s = "S22 Auto-create database & tabel"
    created_databases.clear()
    created_tables.clear()
    orig_connect = bot.mysql.connector.connect
    orig_db_name = bot.DB_NAME
    orig_profile_db_name = bot.PROFILE_DB_NAME

    def fresh_connect(**kwargs):
        dbname = kwargs.get("database")
        if dbname and dbname not in created_databases:
            raise bot.mysql.connector.Error(
                "1049 (42000): Unknown database '{}'".format(dbname)
            )
        return FakeConnection(DB, dbname)

    try:
        bot.DB_NAME = "sidatu_baru_test"
        bot.PROFILE_DB_NAME = "govcsirt_profil_baru_test"
        bot.mysql.connector.connect = fresh_connect

        try:
            bot.connect_to_db()
            main_exit = None
        except SystemExit as exc:
            main_exit = exc.code
        check(
            s,
            "database utama sidatu TIDAK dibuat otomatis (bot berhenti bila belum ada)",
            main_exit == 1 and "sidatu_baru_test" not in created_databases,
            (main_exit, created_databases),
        )
        check(
            s,
            "tabel database utama TIDAK dibuat otomatis",
            created_tables == [],
            created_tables,
        )

        prof_conn = bot.connect_profile_db()
        check(
            s,
            "database profil belum ada -> dibuat otomatis",
            "govcsirt_profil_baru_test" in created_databases,
            created_databases,
        )
        check(
            s,
            "koneksi profil memakai database yang baru dibuat",
            prof_conn.database == "govcsirt_profil_baru_test",
            prof_conn.database,
        )
        check(
            s,
            "tabel telegram_user_profiles dibuat otomatis",
            "telegram_user_profiles" in created_tables,
            created_tables,
        )
        check(
            s,
            "tabel database utama tidak ikut dibuat lewat profil",
            not any(
                tabel in created_tables
                for tabel in ("notifikasi_all", "klasifikasi", "akseslog")
            ),
            created_tables,
        )
    finally:
        bot.mysql.connector.connect = orig_connect
        bot.DB_NAME = orig_db_name
        bot.PROFILE_DB_NAME = orig_profile_db_name

    # ------------------------------------------------------------------
    # S23. Laporan log harian 16:00-16:00 & retensi harian
    # ------------------------------------------------------------------
    s = "S23 Laporan log harian 16:00-16:00"
    check(
        s,
        "periode laporan 16:00 hari sebelumnya s.d. 16:00 hari ini",
        bot.periode_laporan_log_harian(datetime(2026, 12, 18, 16, 0, 1))
        == (datetime(2026, 12, 17, 16, 0), datetime(2026, 12, 18, 16, 0)),
        bot.periode_laporan_log_harian(datetime(2026, 12, 18, 16, 0, 1)),
    )
    check(
        s,
        "sebelum jam 16:00 memakai periode yang berakhir kemarin 16:00",
        bot.periode_laporan_log_harian(datetime(2026, 12, 18, 15, 59, 59))
        == (datetime(2026, 12, 16, 16, 0), datetime(2026, 12, 17, 16, 0)),
    )
    check(
        s,
        "hitung mundur ke jadwal 16:00 (dari 10:00 = 6 jam)",
        abs(
            bot.seconds_until_next_log_report(datetime(2026, 12, 18, 10, 0, 0))
            - 21600
        )
        < 1e-6,
    )
    check(
        s,
        "hitung mundur ke jadwal 16:00 (dari 17:00 = 23 jam)",
        abs(
            bot.seconds_until_next_log_report(datetime(2026, 12, 18, 17, 0, 0))
            - 82800
        )
        < 1e-6,
    )

    def buat_log(lid, waktu, uid, nama, instansi, no_notif):
        return {
            "id": lid,
            "waktu": waktu,
            "telegram_user_id": uid,
            "nama": nama,
            "nama_csirt": "CSIRT X",
            "instansi": instansi,
            "email": "x@contoh.id",
            "no_notif": no_notif,
            "jenis_notifikasi": "Anomali Trafik",
            "respon_awal": 0,
            "respon_akhir": 1,
            "keterangan": "respon diubah 0 menjadi 1",
        }

    DB.log_permintaan = [
        buat_log(1, datetime(2026, 12, 17, 15, 59, 59), 1, "Lama Satu", "Instansi Alpha", "LAMA-1"),
        buat_log(2, datetime(2026, 12, 17, 16, 0, 0), 2, "Awal Dua", "Instansi Alpha", "NOTIF-A"),
        buat_log(3, datetime(2026, 12, 18, 10, 0, 0), 3, "Tengah Tiga", "Instansi Beta", "NOTIF-B"),
        buat_log(4, datetime(2026, 12, 18, 16, 0, 0), 4, "Batas Empat", "Instansi Beta", "BARU-1"),
    ]
    ctx.bot.documents.clear()
    await bot.kirim_laporan_log_harian(
        ctx.bot, now=datetime(2026, 12, 18, 16, 0, 1)
    )
    report_doc = ctx.bot.documents[-1] if ctx.bot.documents else {}
    check(
        s,
        "laporan log dikirim ke Telegram admin",
        len(ctx.bot.documents) == 1
        and report_doc.get("chat_id") == bot.LOG_REPORT_CHAT_ID,
        ctx.bot.documents,
    )
    check(
        s,
        "nama file laporan log periode benar",
        report_doc.get("filename")
        == "log_harian_govcsirt_20261217_1600_20261218_1600.csv",
        report_doc.get("filename"),
    )
    report_rows = list(
        csv.reader(io.StringIO(report_doc.get("content", b"").decode("utf-8")))
    )
    check(
        s,
        "CSV laporan hanya memuat periode 16:00-16:00 (mulai inklusif, akhir eksklusif)",
        len(report_rows) == 3
        and [row[7] for row in report_rows[1:]] == ["NOTIF-A", "NOTIF-B"],
        report_rows,
    )
    report_caption = report_doc.get("caption") or ""
    check(
        s,
        "caption memuat periode, total, & per instansi",
        "17/12/2026 16:00 – 18/12/2026 16:00" in report_caption
        and "Total permintaan: 2" in report_caption
        and "Instansi Beta" in report_caption,
        report_caption,
    )
    check(
        s,
        "CSV laporan tidak memuat password",
        b"P@ss!2026" not in report_doc.get("content", b""),
    )

    old_time = datetime(2026, 12, 18, 16, 0) - timedelta(days=31)
    recent_time = datetime(2026, 12, 18, 16, 0) - timedelta(days=5)
    before_count = len(DB.log_permintaan)
    DB.log_permintaan.extend(
        [
            buat_log(5, old_time, 5, "Old Lima", "Instansi Alpha", "OLD-1"),
            buat_log(6, recent_time, 6, "Recent Enam", "Instansi Beta", "RECENT-1"),
        ]
    )
    terhapus = bot.hapus_log_kedaluwarsa(sekarang=datetime(2026, 12, 18, 16, 0))
    check(
        s,
        "retensi menghapus log lebih tua dari LOG_RETENTION_DAYS (30 hari)",
        terhapus == 1 and len(DB.log_permintaan) == before_count + 1,
        (terhapus, len(DB.log_permintaan)),
    )
    check(
        s,
        "log dalam masa retensi tetap tersimpan",
        any(row["waktu"] == recent_time for row in DB.log_permintaan)
        and not any(row["waktu"] == old_time for row in DB.log_permintaan),
    )

    # ------------------------------------------------------------------
    # Ringkasan
    # ------------------------------------------------------------------
    total = len(results)
    passed = sum(1 for _, _, ok in results if ok)
    failed = total - passed
    print("\n" + "=" * 60)
    print(f"TOTAL: {total} pemeriksaan | PASS: {passed} | FAIL: {failed}")
    if failed:
        print("\nPemeriksaan gagal:")
        for scenario, name, ok in results:
            if not ok:
                print(f" - {scenario}: {name}")
        return 1
    print("Semua skenario LULUS.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
