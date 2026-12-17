-- Database terpisah untuk profil/data diri dan log permintaan Telegram.
-- Database utama (sidatu) TIDAK perlu diubah sama sekali.
CREATE DATABASE IF NOT EXISTS govcsirt_bot CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE govcsirt_bot;

CREATE TABLE IF NOT EXISTS telegram_user_profiles (
  telegram_user_id BIGINT PRIMARY KEY,
  nama VARCHAR(255),
  nama_csirt VARCHAR(255),
  instansi VARCHAR(255),
  hp VARCHAR(50),
  email VARCHAR(255),
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- Log permintaan password untuk panel admin & laporan log harian
CREATE TABLE IF NOT EXISTS log_permintaan (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  waktu DATETIME NOT NULL,
  telegram_user_id BIGINT NULL,
  nama VARCHAR(255),
  nama_csirt VARCHAR(255),
  instansi VARCHAR(255),
  email VARCHAR(255),
  no_notif VARCHAR(100),
  jenis_notifikasi VARCHAR(100),
  respon_awal INT NULL,
  respon_akhir INT NULL,
  keterangan TEXT,
  INDEX idx_log_permintaan_waktu (waktu),
  INDEX idx_log_permintaan_notif (no_notif)
);
