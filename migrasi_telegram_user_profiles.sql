-- Database terpisah untuk profil/data diri Telegram.
-- Database utama (sidatu) TIDAK perlu diubah sama sekali.
CREATE DATABASE IF NOT EXISTS govcsirt_bot;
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
