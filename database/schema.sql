CREATE DATABASE IF NOT EXISTS finsight CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE finsight;
CREATE TABLE IF NOT EXISTS users (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 name VARCHAR(120) NOT NULL,
 email VARCHAR(254) NOT NULL UNIQUE,
 password_hash VARCHAR(255) NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS categories (
 id SMALLINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 name VARCHAR(60) NOT NULL,
 type ENUM('Income','Expense') NOT NULL,
 UNIQUE KEY uq_category_name_type(name,type)
);
CREATE TABLE IF NOT EXISTS transactions (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 user_id BIGINT UNSIGNED NOT NULL,
 category_id SMALLINT UNSIGNED NOT NULL,
 type ENUM('Income','Expense') NOT NULL,
 amount DECIMAL(12,2) NOT NULL CHECK(amount>0),
 description VARCHAR(240) NOT NULL,
 transaction_date DATE NOT NULL,
 recurring_transaction_id BIGINT UNSIGNED NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_tx_user_date(user_id,transaction_date),
 INDEX idx_tx_user_category(user_id,category_id),
 CONSTRAINT fk_tx_user FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
 CONSTRAINT fk_tx_category FOREIGN KEY(category_id) REFERENCES categories(id)
);
CREATE TABLE IF NOT EXISTS budgets (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 user_id BIGINT UNSIGNED NOT NULL,
 category_id SMALLINT UNSIGNED NULL,
 month_start DATE NOT NULL,
 amount DECIMAL(12,2) NOT NULL CHECK(amount>0),
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 overall_key TINYINT GENERATED ALWAYS AS (IF(category_id IS NULL,1,NULL)) STORED,
 UNIQUE KEY uq_overall_budget(user_id,month_start,overall_key),
 UNIQUE KEY uq_category_budget(user_id,category_id,month_start),
 INDEX idx_budget_user_month(user_id,month_start),
 CONSTRAINT fk_budget_user FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
 CONSTRAINT fk_budget_category FOREIGN KEY(category_id) REFERENCES categories(id)
);
CREATE TABLE IF NOT EXISTS recurring_transactions (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 user_id BIGINT UNSIGNED NOT NULL,
 category_id SMALLINT UNSIGNED NOT NULL,
 type ENUM('Income','Expense') NOT NULL,
 amount DECIMAL(12,2) NOT NULL CHECK(amount>0),
 description VARCHAR(240) NOT NULL,
 frequency ENUM('Weekly','Monthly','Yearly') NOT NULL,
 next_due DATE NOT NULL,
 active BOOLEAN NOT NULL DEFAULT TRUE,
 last_processed_at DATETIME NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_recurring_due(active,next_due),
 INDEX idx_recurring_user(user_id,active),
 CONSTRAINT fk_rec_user FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
 CONSTRAINT fk_rec_category FOREIGN KEY(category_id) REFERENCES categories(id)
);
ALTER TABLE transactions ADD CONSTRAINT fk_tx_recurring FOREIGN KEY(recurring_transaction_id) REFERENCES recurring_transactions(id) ON DELETE SET NULL;
CREATE TABLE IF NOT EXISTS password_resets (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 user_id BIGINT UNSIGNED NOT NULL,
 token_hash VARCHAR(255) NOT NULL,
 expires_at DATETIME NOT NULL,
 used_at DATETIME NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_reset_user(user_id,expires_at),
 CONSTRAINT fk_reset_user FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS notification_preferences (
 user_id BIGINT UNSIGNED NOT NULL,
 preference ENUM('budget_alerts','recurring_reminders','monthly_summary') NOT NULL,
 enabled BOOLEAN NOT NULL DEFAULT TRUE,
 PRIMARY KEY(user_id,preference),
 CONSTRAINT fk_pref_user FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
