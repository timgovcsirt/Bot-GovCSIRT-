# Bot Telegram Gov-CSIRT — Layanan Permintaan Password Notifikasi

**Versi:** 1.2.0  
**Tanggal rilis:** 17 Desember 2026  
**Bot:** @govcsirtbot (token diatur lewat environment variable)  
**Repositori:** https://github.com/timgovcsirt/Bot-GovCSIRT-

Bot Telegram resmi **Gov-CSIRT** untuk melayani permintaan password dokumen notifikasi. Pengguna mengisi data diri sekali (tersimpan terikat ke Telegram user ID), memasukkan token notifikasi terenkripsi, lalu menerima password dokumen. Riwayat percakapan dibersihkan otomatis demi keamanan, dan admin Gov-CSIRT memiliki panel untuk memantau statistik serta mengekspor log.

---

## Daftar Fitur

### Layanan Pengguna

- **Menu utama dua tombol**
  - `Permintaan Password Notifikasi` — alur permintaan password.
  - `Aduan/Diskusi/Lainnya` — tautan ke hotline Telegram `@GovCSIRT_ID` (https://t.me/GovCSIRT_ID).
- **Sambutan otomatis** — pesan apa pun tanpa sesi aktif (termasuk `/start`) langsung dibalas sambutan singkat + menu layanan, tanpa harus mengetik `/start`.
- **Pengisian data diri bertahap** dengan pertanyaan satu per satu:
  1. Nama lengkap
  2. Nama CSIRT
  3. Asal instansi
  4. No. HP (validasi `^\+?\d{10,15}$`)
  5. Email (validasi format email)
- **Penghapusan bubble tanya-jawab** — setiap kali pengguna menjawab, bubble jawaban pengguna dan bubble pertanyaan bot dihapus. Jika format HP/email salah, pertanyaan diulang tanpa mengulang dari awal.
- **Ringkasan data diri (recap)** dalam satu bubble setelah email terisi, lalu bot meminta token notifikasi.
- **Profil tersimpan per Telegram user ID** di database terpisah (`telegram_user_profiles`). Permintaan berikutnya dari user yang sama langsung menampilkan recap data diri tersimpan dan meminta token, **tanpa bertanya ulang**.
- **Token notifikasi terenkripsi AES-256-GCM** (format `base64(nonce[12] || ciphertext || tag[16])`).
- **Batas percobaan token**: maksimal 3 kesalahan per sesi; sesi dihentikan dan diarahkan ke menu sambutan.
- **Password dikirim dengan spoiler MarkdownV2** (`||password||`).
- **Terima kasih + pemberitahuan keamanan** setelah password terkirim: "Terima kasih telah menggunakan layanan Gov-CSIRT." dan info bahwa riwayat chat dihapus otomatis dalam 60 detik.
- **Auto-cleanup riwayat chat** 60 detik setelah password terkirim (menu, recap, token, password, pesan terima kasih). Bubble pertanyaan/jawaban data diri sudah terhapus saat proses pengisian.
- **SKM/survei opsional (default dimatikan)** — flag `KIRIM_SKM=0`. Jika diaktifkan (`KIRIM_SKM=1`): SKM dikirim **setelah** riwayat terhapus, dibungkus spoiler (`<tg-spoiler>`), lalu dihapus otomatis 60 detik kemudian.
- **Penerusan permintaan ke channel** (`TELEGRAM_CHANNEL_ID`) berisi informasi pengguna, data diri, nomor notifikasi, dan jenis notifikasi.

### Administrasi & Keamanan

- **Panel admin khusus** Telegram ID `6158960003` (dapat diubah lewat `ADMIN_USER_ID`) dengan perintah `/admin`:
  - Ringkasan total notifikasi, sudah/belum diminta password, diakses hari ini, aktivitas permintaan hari ini.
  - Rekap per instansi (jumlah permintaan, notifikasi unik, pengguna, aktivitas hari ini).
  - **Export log akses (CSV)** — `akseslog` diperkaya data profil (nama, nama CSIRT, instansi, email, klasifikasi, status notifikasi).
  - **Export status notifikasi (CSV)** — seluruh notifikasi beserta status sudah/belum diakses dan pemohon terakhir.
  - Password notifikasi **tidak pernah disertakan** dalam file export.
- **Log permintaan di database profil & laporan otomatis** — setiap password notifikasi yang berhasil diakses dicatat ke tabel `log_permintaan` di database profil. Panel admin membaca log dari database profil ini. Retensi harian `LOG_RETENTION_DAYS` (default 30 hari) menghapus log lama otomatis. Setiap hari pukul **16:00** (zona waktu server) bot mengirim CSV laporan log ke Telegram admin (`LOG_REPORT_CHAT_ID`, default `ADMIN_USER_ID`) untuk periode **pukul 16:00 hari sebelumnya s.d. pukul 16:00 hari ini** (`log_harian_govcsirt_<mulai>_<akhir>.csv`).
- **Database profil terpisah** — data diri Telegram disimpan di database sendiri (`PROFILE_DB_*`), sehingga skema database utama `sidatu` tidak perlu diubah.
- **Bypass BSSN** — email `@bssn.go.id` dengan `id_sh` tertentu (`BSSN_BYPASS_ID_SH`, default `2476,894`) tetap di-update status responnya.
- **Daftar user dikecualikan** (`EXCLUDED_USERS`) — tidak mengubah status respon.
- **Audit log** `akseslog` mencatat perubahan status notifikasi beserta Telegram user ID pelaku.
- **Redisbursement/Resiliensi** — reconnect otomatis koneksi database utama & profil, error handler global python-telegram-bot, retry failure aman (gagal kirim channel/hapus pesan tidak menghentikan alur).
- **Log bersih** — log HTTP `httpx` diredam agar token bot tidak tercetak di log.

- **Auto-create database profil terpisah** — saat start, jika database profil (`govcsirt_bot`) belum ada, bot membuat database-nya otomatis; tabel `telegram_user_profiles` dibuat otomatis dengan `CREATE TABLE IF NOT EXISTS` (membutuhkan hak `CREATE` pada user DB profil). **Database utama `sidatu` tidak dibuat/diubah otomatis** — database dan tabelnya (`notifikasi_all`, `klasifikasi`, `akseslog`) wajib sudah tersedia; bila belum ada, bot berhenti dengan error koneksi.

---

## Alur Bisnis

### 1. Pengguna baru — mengisi data diri

```mermaid
flowchart TD
    A[User kirim pesan apa saja / /start] --> B[Bot: Terima kasih telah menghubungi Gov-CSIRT + menu layanan]
    B --> C[User klik Permintaan Password Notifikasi]
    C --> D{Profil telegram_user_id ada di DB profil?}
    D -- Belum --> E[Bot tanya: Nama lengkap]
    E --> F[Nama CSIRT]
    F --> G[Asal instansi]
    G --> H[No. HP - divalidasi]
    H --> I[Email - divalidasi]
    I --> J[Simpan profil ke telegram_user_profiles]
    J --> K[Bot kirim recap data diri 1 bubble + minta Token Notifikasi]
    D -- Sudah --> K2[Bot kirim recap profil tersimpan + minta Token Notifikasi]
    K --> L[User masukkan Token Notifikasi]
    K2 --> L
```

Detail pada tahap pengisian data diri:

1. Setiap jawaban user memicu penghapusan bubble jawaban user + bubble pertanyaan bot sebelumnya.
2. Jawaban kosong / No. HP tidak valid / email tidak valid ditolak dan bot mengirim pertanyaan ulang untuk field yang sama.
3. Data diri tersimpan di memori selama sesi lalu di-upsert ke tabel `telegram_user_profiles` saat email valid.

### 2. Pengguna memasukkan token notifikasi

```mermaid
flowchart TD
    A[Terima Token Notifikasi] --> B[Base64 & dekripsi AES-GCM]
    B --> C{Token valid?}
    C -- Tidak --> D[Tambah percobaan; maks 3x]
    D --> E{>=3?}
    E -- Ya --> F[Sesi dihentikan, state dihapus]
    E -- Tidak --> G[Balas token tidak valid + sisa percobaan]
    C -- Ya --> H[SELECT notifikasi_all JOIN klasifikasi WHERE no_notif]
    H --> I{no_notif ditemukan?}
    I -- Tidak --> J[Balas: Token tidak valid + terima kasih]
    I -- Ya --> K[Kirim password dengan spoiler MarkdownV2]
    K --> L{User dikecualikan / email @bssn.go.id?}
    L -- Bukan / bypass --> M[Respon: 0/6->1, 7->8; UPDATE jam_respon + INSERT akseslog]
    L -- Dikecualikan / non-bypass BSSN --> N[Tidak update respon/log]
    M --> O[Kirim terima kasih layanan + info riwayat dihapus 60 detik]
    N --> O
    O --> P[Forward data ke channel TELEGRAM_CHANNEL_ID]
    P --> Q[Setelah 60 detik: hapus riwayat chat]
    Q --> R{SKM diaktifkan dan diperlukan?}
    R -- Ya --> S[Kirim SKM terspoiler, lalu hapus 60 detik kemudian]
    R -- Tidak --> T[Selesai]
```

### 3. Pemetaan status `respon`

| Nilai `respon` | Arti di alur | Aksi saat password diminta |
|---|---|---|
| `0`, `6` | Belum diakses | Diubah menjadi `1` (bila tidak dikecualikan) |
| `7` | Belum diakses (jalur khusus) | Diubah menjadi `8` |
| `1`, `8` | Sudah diakses | Tidak berubah; dianggap sudah diakses pada statistik admin |

> Definisi "sudah diakses" pada panel admin: `respon ∈ {1, 8}`. Nilai lain dihitung "belum diakses".

### 4. Urutan pola pesan setelah password terkirim

1. Bubble password (`MarkdownV2` spoiler `||...||`).
2. Bubble terima kasih layanan + "Riwayat chat ini akan dihapus otomatis dalam 60 detik."
3. 60 detik kemudian: seluruh riwayat sesi dihapus dari chat.
4. Bila `KIRIM_SKM=1` dan diperlukan: bubble SKM (survei) dikirim terspoiler, lalu dihapus 60 detik kemudian.
   Default rilis ini `KIRIM_SKM=0` (SKM tidak dikirim sama sekali).

---

## Arsitektur & Database

Bot memakai **dua koneksi database terpisah**:

### A. Database utama (tetap, tanpa perubahan skema): default `sidatu`

| Tabel | Kolom dipakai | Fungsi |
|---|---|---|
| `notifikasi_all` | `no_notif`, `password`, `respon`, `klasifikasi`, `id_sh`, `jam_respon` | Sumber password notifikasi & status respon |
| `klasifikasi` | `kode`, `klasifikasi` | Nama jenis notifikasi |
| `akseslog` | `user_ip`, `username`, `keterangan`, `waktu` | Audit log perubahan status respon |

Query yang dilakukan bot (contoh):

```sql
SELECT password, respon, klasifikasi.klasifikasi
FROM notifikasi_all
INNER JOIN klasifikasi ON notifikasi_all.klasifikasi = klasifikasi.kode
WHERE no_notif = %s;

UPDATE notifikasi_all SET respon = %s, jam_respon = %s WHERE no_notif = %s;

INSERT INTO akseslog (user_ip, username, keterangan, waktu)
VALUES ('Telegram', 'bot', 'ubah status no_notif: <no_notif> (telegram user_id: <id>)', CURRENT_TIME());
```

### B. Database profil terpisah (implementasi bot): default `govcsirt_bot`

Tabel `telegram_user_profiles` (dibuat otomatis oleh bot saat start, atau via `migrasi_telegram_user_profiles.sql`):

| Kolom | Tipe | Keterangan |
|---|---|---|
| `telegram_user_id` | BIGINT PK | ID Telegram pengguna (kunci data diri) |
| `nama` | VARCHAR(255) | Nama lengkap |
| `nama_csirt` | VARCHAR(255) | Nama CSIRT |
| `instansi` | VARCHAR(255) | Asal instansi |
| `hp` | VARCHAR(50) | Nomor HP |
| `email` | VARCHAR(255) | Email |
| `created_at` | DATETIME | Waktu dibuat |
| `updated_at` | DATETIME | Waktu diperbarui |

Tabel `log_permintaan` (log permintaan password untuk panel admin & laporan harian):

| Kolom | Tipe | Keterangan |
|---|---|---|
| `id` | BIGINT PK AI | ID log |
| `waktu` | DATETIME | Waktu permintaan (mengikuti waktu server) |
| `telegram_user_id` | BIGINT | Telegram user ID pemohon |
| `nama`, `nama_csirt`, `instansi`, `email` | VARCHAR | Data diri pemohon saat permintaan |
| `no_notif` | VARCHAR(100) | Nomor notifikasi yang diakses |
| `jenis_notifikasi` | VARCHAR(100) | Klasifikasi notifikasi |
| `respon_awal`, `respon_akhir` | INT | Nilai respon sebelum/sesudah |
| `keterangan` | TEXT | Status perubahan respon |

---

## Konfigurasi Environment

Semua konfigurasi dibaca dari environment variable atau file `.env` di direktori kerja. Salin `.env.example` menjadi `.env`.

| Variabel | Wajib | Default | Keterangan |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Ya | - | Token bot dari @BotFather |
| `TELEGRAM_CHANNEL_ID` | Ya | - | Chat ID channel tujuan forward permintaan (mis. `-1001234567890`) |
| `DB_HOST` | Tidak | `localhost` | Host database utama `sidatu` |
| `DB_PORT` | Tidak | `3306` | Port database utama |
| `DB_USER` | Tidak | `root` | User database utama |
| `DB_PASSWORD` | Ya | - | Password database utama |
| `DB_NAME` | Tidak | `sidatu` | Nama database utama |
| `PROFILE_DB_HOST` | Tidak | `DB_HOST` | Host database profil terpisah |
| `PROFILE_DB_PORT` | Tidak | `DB_PORT` | Port database profil |
| `PROFILE_DB_USER` | Tidak | `DB_USER` | User database profil |
| `PROFILE_DB_PASSWORD` | Tidak | `DB_PASSWORD` | Password database profil |
| `PROFILE_DB_NAME` | Tidak | `govcsirt_bot` | Nama database profil |
| `AES_KEY` | Ya | - | Kunci AES 16/24/32 byte (rekomendasi 32 byte hex 64 karakter) untuk dekripsi token |
| `ADMIN_USER_ID` | Tidak | `6158960003` | Telegram user ID yang boleh membuka `/admin` |
| `EXCLUDED_USERS` | Tidak | kosong | Daftar Telegram user_id dipisah koma yang tidak mengubah status respon |
| `BSSN_BYPASS_ID_SH` | Tidak | `2476,894` | Daftar `id_sh` yang boleh bypass update status untuk email `@bssn.go.id` |
| `CONTACT_URL` | Tidak | `https://t.me/GovCSIRT_ID` | Tautan tombol Aduan/Diskusi/Lainnya |
| `SURVEY_URL` | Tidak | tautan SKM | Tautan survei SKM |
| `KIRIM_SKM` | Tidak | `0` | `1` = aktifkan pengiriman SKM, `0` = tidak dikirim |
| `HISTORY_CLEANUP_DELAY_SECONDS` | Tidak | `60` | Jeda penghapusan riwayat chat (detik) |

> Jangan pernah commit `.env` ke repository. File `.gitignore` sudah mengecualikannya.

### Format Token Notifikasi

Token yang dimasukkan pengguna adalah base64 dari `nonce (12 byte) || ciphertext || tag GCM (16 byte)`, dienkripsi AES-GCM dengan `AES_KEY` dan plaintext berupa `no_notif` (mis. `NOTIF-001`).

Contoh generator token (jalankan di lingkungan server yang memegang `AES_KEY`):

```python
import base64, os
from Crypto.Cipher import AES

AES_KEY_HEX = os.environ["AES_KEY"]      # 64 karakter hex = 32 byte
key = bytes.fromhex(AES_KEY_HEX)

def buat_token(no_notif: str) -> str:
    cipher = AES.new(key, AES.MODE_GCM, nonce=os.urandom(12))
    ciphertext, tag = cipher.encrypt_and_digest(no_notif.encode("utf-8"))
    return base64.b64encode(cipher.nonce + ciphertext + tag).decode("ascii")

print(buat_token("NOTIF-001"))
```

---

## Panel Admin

Akses: kirim `/admin` ke bot dari Telegram user ID yang sama dengan `ADMIN_USER_ID` (default `6158960003`). Pengguna lain mendapat pesan "Akses ditolak. Panel admin hanya untuk admin Gov-CSIRT."

Tombol panel:

| Tombol | Fungsi |
|---|---|
| 🔄 Muat Ulang | Memuat ulang ringkasan status terbaru |
| 🏢 Per Instansi | Daftar instansi + total permintaan, notifikasi unik, pengguna unik, aktivitas hari ini |
| 📥 Export Log (CSV) | Mengirim file `akseslog_govcsirt_<timestamp>.csv` |
| 📥 Export Notifikasi (CSV) | Mengirim file `notifikasi_govcsirt_<timestamp>.csv` |

Isi ringkasan:

- Total notifikasi
- Sudah diminta password (diakses) `respon ∈ {1,8}`
- Belum diminta password
- Rincian distribusi nilai respon
- Hari ini (tanggal lokal server): password sudah diakses hari ini, password belum diakses, aktivitas permintaan tercatat hari ini
- Instansi dengan permintaan

Panel admin membaca **notifikasi dari database utama (`sidatu`)** dan **log permintaan dari database profil (`log_permintaan`)**, lalu memetakan instansi dari `telegram_user_id` → profil. Jika log lama tidak memuat `telegram_user_id`, instansi tampil "Tidak diketahui".

Catatan: tabel `notifikasi_all` tidak memiliki kolom tanggal dibuat, sehingga angka "belum diakses" bersifat kumulatif.

---

## Pengujian

Tersedia uji fungsional end-to-end dengan database palsu (in-memory) dan Telegram palsu — tidak membutuhkan MySQL maupun jaringan, serta tidak mengirim pesan sungguhan:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python uji_bot_palsu.py
```

Cakupan uji (125+ pemeriksaan): sambutan teks bebas, menu, pengisian data diri bertahap, validasi HP/email, penghapusan pasangan bubble tanya-jawab, recap, simpan profil ke DB terpisah, penggunaan ulang profil, token invalid/base64/AES, batas 3 percobaan, update respon + akseslog, bypass BSSN, user dikecualikan, forward channel, cleanup riwayat, opsi SKM, panel admin & export CSV, serta isolasi query database utama vs profil.

---

## Tutorial Deploy

### Prasyarat

- Server Linux (disarankan Ubuntu 22.04/24.04 LTS) dengan akses SSH.
- Python **3.10+** (diuji di Python 3.11).
- MySQL/MariaDB server yang menampung database utama `sidatu` (skema tidak diubah).
- Bot Telegram sudah dibuat via @BotFather dan token tersedia.
- Channel tujuan (`TELEGRAM_CHANNEL_ID`) sudah ada dan bot sudah ditambahkan sebagai admin/member yang dapat mengirim pesan.
- Git.

### 1. Clone repositori

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin govcsirt 2>/dev/null || true
sudo mkdir -p /opt/gov-csirt-bot
sudo chown govcsirt:govcsirt /opt/gov-csirt-bot
sudo -u govcsirt git clone https://github.com/timgovcsirt/Bot-GovCSIRT-.git /opt/gov-csirt-bot
cd /opt/gov-csirt-bot
```

### 2. Siapkan virtualenv & dependensi

```bash
sudo -u govcsirt python3 -m venv .venv
sudo -u govcsirt .venv/bin/pip install --upgrade pip
sudo -u govcsirt .venv/bin/pip install -r requirements.txt
```

### 3. Siapkan database

**Database utama `sidatu`** — **wajib sudah ada beserta tabelnya** dan tidak dibuat/diubah otomatis oleh bot. Pastikan user database bot punya hak:

```sql
GRANT SELECT, UPDATE ON sidatu.notifikasi_all TO 'USER_BOT'@'HOST_DB';
GRANT SELECT ON sidatu.klasifikasi TO 'USER_BOT'@'HOST_DB';
GRANT SELECT, INSERT ON sidatu.akseslog TO 'USER_BOT'@'HOST_DB';
FLUSH PRIVILEGES;
```

**Database profil terpisah** — boleh dibuat manual sebagai admin DB, atau dibiarkan kosong agar bot membuat database + tabelnya otomatis saat start (butuh hak `CREATE`). Contoh bila ingin disiapkan manual:

```sql
CREATE DATABASE IF NOT EXISTS govcsirt_bot CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'govcsirt_profile'@'127.0.0.1' IDENTIFIED BY 'GANTI_PASSWORD_KUAT';
GRANT SELECT, INSERT, UPDATE, CREATE, INDEX ON govcsirt_bot.* TO 'govcsirt_profile'@'127.0.0.1';
FLUSH PRIVILEGES;
```

Buat tabelnya (file `migrasi_telegram_user_profiles.sql`):

```bash
mysql -u root -p < migrasi_telegram_user_profiles.sql
```

> Bot juga otomatis menjalankan `CREATE TABLE IF NOT EXISTS telegram_user_profiles` saat start. Jika user DB tidak diberi hak `CREATE`, jalankan file migrasi di atas secara manual.

Jika database profil berada di server lain, isi `PROFILE_DB_HOST`, `PROFILE_DB_PORT`, `PROFILE_DB_USER`, `PROFILE_DB_PASSWORD`, `PROFILE_DB_NAME` tersendiri.

### 4. Isi konfigurasi `.env`

```bash
cd /opt/gov-csirt-bot
sudo -u govcsirt cp .env.example .env
sudo -u govcsirt chmod 600 .env
sudo -u govcsirt nano .env
```

Isi minimal:

```env
TELEGRAM_BOT_TOKEN=123456:ISI_TOKEN_BOT
TELEGRAM_CHANNEL_ID=-1001234567890
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=USER_BOT
DB_PASSWORD=PASSWORD_DB_UTAMA
DB_NAME=sidatu

PROFILE_DB_HOST=127.0.0.1
PROFILE_DB_USER=govcsirt_profile
PROFILE_DB_PASSWORD=GANTI_PASSWORD_KUAT
PROFILE_DB_NAME=govcsirt_bot

AES_KEY=<64 karakter hex = 32 byte, HARUS SAMA dengan kunci pembuat token>
ADMIN_USER_ID=6158960003
CONTACT_URL=https://t.me/GovCSIRT_ID
KIRIM_SKM=0
```

> `AES_KEY` harus sama dengan kunci yang dipakai sistem pembuat token notifikasi. Jika berbeda, semua token akan gagal didekripsi.

### 5. Uji jalan manual

```bash
cd /opt/gov-csirt-bot
sudo -u govcsirt .venv/bin/python bot_password_govcsirt.py
```

Pastikan log menampilkan `Memulai bot Telegram Gov-CSIRT v1.2.0...` dan `Application started`. Uji di Telegram: kirim pesan apa saja ke bot, klik Permintaan Password Notifikasi, isi data diri, masukkan token. Hentikan dengan `Ctrl+C`.

### 6. Jalankan sebagai service systemd

Salin unit service:

```bash
sudo cp deploy/govcsirt-bot.service /etc/systemd/system/govcsirt-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now govcsirt-bot
```

Cek status dan log:

```bash
sudo systemctl status govcsirt-bot
sudo journalctl -u govcsirt-bot -f
```

> Service membaca `.env` lewat `WorkingDirectory` + pemuat `.env` internal dan `EnvironmentFile`. Pastikan path `/opt/gov-csirt-bot` dan user `govcsirt` sesuai.

### 7. Verifikasi fungsional

1. Dari akun Telegram biasa: kirim pesan apa saja → muncul sambutan + menu.
2. Klik **Permintaan Password Notifikasi** → isi data diri bertahap → recap → masukkan token → password muncul dengan spoiler → terima kasih + info 60 detik → riwayat hilang.
3. Dari akun kedua (Telegram ID sama): klik permintaan password → langsung recap tersimpan tanpa isi ulang.
4. Dari akun admin `ADMIN_USER_ID`: kirim `/admin` → cek ringkasan, tombol Per Instansi, Export Log CSV, Export Notifikasi CSV.
5. Cek database utama: `respon` & `jam_respon` berubah, `akseslog` bertambah.
6. Cek database profil: baris baru di `telegram_user_profiles`.

### 8. Update / deploy ulang

```bash
cd /opt/gov-csirt-bot
sudo -u govcsirt git pull
sudo -u govcsirt .venv/bin/pip install -r requirements.txt
sudo systemctl restart govcsirt-bot
sudo journalctl -u govcsirt-bot -n 50 --no-pager
```

### 9. Backup

- Backup rutin database `govcsirt_bot` (profil) dan database `sidatu`.
- Simpan `.env` dan `AES_KEY` di secret manager/backup terpisah dengan akses terbatas.
- Jangan buat backup `.env` di repositori Git.

### Catatan produksi & keamanan

- Gunakan user database dengan hak minimum (least privilege), pisahkan user DB utama dan DB profil bila memungkinkan.
- Batasi akses file `.env` (`chmod 600`), jangan pernah membagikan token bot di chat/issue tracker.
- Bot berjalan dengan long polling (tanpa webhook), jadi tidak memerlukan port inbound; cukup outbound HTTPS ke `api.telegram.org`.
- Revoke token bot di @BotFather bila pernah bocor lalu ganti di `.env`.
- Panel admin hanya menampilkan dan mengekspor data; password notifikasi tidak pernah diekspor ke CSV.
- `HISTORY_CLEANUP_DELAY_SECONDS=60`, `KIRIM_SKM=0`, dan `LOG_REPORT_HOUR=16` adalah setelan default rilis ini.
- **Zona waktu server penting**: jadwal laporan 16:00 dan periode 16:00–16:00 memakai waktu lokal server. Set `sudo timedatectl set-timezone Asia/Jakarta` (WIB) agar sesuai waktu Indonesia.
- Laporan log harian dijalankan oleh task latar di dalam proses bot (tanpa cron tambahan). Pastikan bot selalu berjalan (`systemctl enable --now govcsirt-bot`); laporan dikirim ke `LOG_REPORT_CHAT_ID` (default admin `6158960003`).


---

## Struktur Repository

```text
.
├── bot_password_govcsirt.py          # Aplikasi bot utama (v1.2.0)
├── uji_bot_palsu.py                  # Uji fungsional end-to-end dengan DB & Telegram palsu
├── requirements.txt                  # Dependensi Python
├── .env.example                      # Contoh konfigurasi environment
├── .gitignore                        # Mengabaikan .env, .venv, log, dll.
├── migrasi_telegram_user_profiles.sql # DDL database profil terpisah
├── deploy/
│   └── govcsirt-bot.service          # Contoh unit systemd
└── README.md
```

---

## Versi & Riwayat Perubahan

| Versi | Tanggal | Perubahan |
|---|---|---|
| **1.2.0** | 17 Des 2026 | Log permintaan dipindah/dicatat ke database profil (`log_permintaan`) dan panel admin membaca log dari sana; retensi harian `LOG_RETENTION_DAYS` (default 30); laporan CSV log harian otomatis tiap jam 16:00 ke `LOG_REPORT_CHAT_ID` untuk periode 16:00–16:00 hari berikutnya. |
| **1.1.1** | 17 Des 2026 | Auto-create dibatasi hanya untuk database profil `govcsirt_bot` + tabel `telegram_user_profiles`. Database utama `sidatu` (beserta tabel `notifikasi_all`, `klasifikasi`, `akseslog`) tidak lagi dibuat/diubah otomatis; harus sudah ada saat start. |
| **1.1.0** | 17 Des 2026 | Auto-create database & tabel: database utama (`sidatu`: `klasifikasi`, `notifikasi_all`, `akseslog`) dan database profil (`govcsirt_bot`: `telegram_user_profiles`) dibuat otomatis saat start bila belum ada; tabel yang sudah ada tidak diubah. |
| **1.0.1** | 17 Des 2026 | Jeda auto-cleanup riwayat chat dinaikkan dari 30 detik menjadi 60 detik (default `HISTORY_CLEANUP_DELAY_SECONDS=60`); teks pemberitahuan mengikuti jeda otomatis. |
| **1.0.0** | 17 Des 2026 | Rilis awal bot Gov-CSIRT: menu layanan, data diri bertahap + hapus bubble, profil tersimpan per Telegram ID di database terpisah, token AES-256-GCM, update respon + bypass BSSN + akseslog, forward channel, auto-cleanup riwayat 30 detik, SKM opsional terspoiler, panel admin `/admin` (ringkasan, per instansi, export CSV log & notifikasi). |

---

## Lisensi / Kepemilikan

Bot ini merupakan bagian layanan **Gov-CSIRT**, Badan Siber dan Sandi Negara (BSSN). Penggunaan dan distribusi mengikuti kebijakan internal Gov-CSIRT.
