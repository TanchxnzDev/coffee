-- =====================================================================
-- Coffee POS schema  (MySQL 8.x / MariaDB 10.4+)
-- แอปรันไฟล์นี้เองทุกครั้งที่เปิด: ใช้ CREATE TABLE IF NOT EXISTS จึงรันซ้ำได้ปลอดภัย
-- ห้ามใช้ ; ภายใน comment หรือ string ในไฟล์นี้ (ตัวแยกคำสั่งใช้ ; แบบง่าย)
-- ชื่อคอลัมน์หลบ reserved word: change -> change_amount, key -> setting_key
-- branch_id เตรียมไว้สำหรับหลายสาขาในอนาคต (ตอนนี้ = 1)
-- =====================================================================

CREATE TABLE IF NOT EXISTS categories (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(100) NOT NULL,
    sort_order  INT NOT NULL DEFAULT 0,
    is_active   TINYINT(1) NOT NULL DEFAULT 1,
    UNIQUE KEY uq_categories_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS products (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    category_id  INT UNSIGNED NOT NULL,
    name         VARCHAR(150) NOT NULL,
    price        DECIMAL(10,2) NOT NULL DEFAULT 0,
    cost         DECIMAL(10,2) NOT NULL DEFAULT 0,
    barcode      VARCHAR(64) NULL,
    image_path   VARCHAR(255) NULL,
    is_active    TINYINT(1) NOT NULL DEFAULT 1,
    track_stock  TINYINT(1) NOT NULL DEFAULT 0,
    stock_qty    DECIMAL(12,2) NOT NULL DEFAULT 0,
    min_stock    DECIMAL(12,2) NOT NULL DEFAULT 0,
    count_frequency ENUM('none','daily','weekly','monthly') NOT NULL DEFAULT 'none',
    created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_products_barcode (barcode),
    KEY ix_products_category (category_id),
    CONSTRAINT fk_products_category FOREIGN KEY (category_id) REFERENCES categories (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS product_options (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    product_id   INT UNSIGNED NOT NULL,
    option_type  ENUM('size','sweetness','topping') NOT NULL,
    option_name  VARCHAR(100) NOT NULL,
    price_delta  DECIMAL(10,2) NOT NULL DEFAULT 0,
    sort_order   INT NOT NULL DEFAULT 0,
    KEY ix_options_product (product_id),
    CONSTRAINT fk_options_product FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS users (
    id             INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    username       VARCHAR(50) NOT NULL,
    full_name      VARCHAR(100) NOT NULL DEFAULT '',
    password_hash  VARCHAR(255) NOT NULL,
    role           ENUM('admin','staff') NOT NULL DEFAULT 'staff',
    is_active      TINYINT(1) NOT NULL DEFAULT 1,
    must_change_password TINYINT(1) NOT NULL DEFAULT 0,
    created_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS orders (
    id              INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    branch_id       INT UNSIGNED NOT NULL DEFAULT 1,
    station_id      INT UNSIGNED NULL,
    order_no        VARCHAR(20) NOT NULL,
    user_id         INT UNSIGNED NULL,
    total           DECIMAL(10,2) NOT NULL DEFAULT 0,
    discount        DECIMAL(10,2) NOT NULL DEFAULT 0,
    grand_total     DECIMAL(10,2) NOT NULL DEFAULT 0,
    payment_method  ENUM('cash','qr','card') NULL,
    received        DECIMAL(10,2) NOT NULL DEFAULT 0,
    change_amount   DECIMAL(10,2) NOT NULL DEFAULT 0,
    status          ENUM('completed','voided','held') NOT NULL,
    business_date   DATE NULL,
    note            VARCHAR(255) NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at    DATETIME NULL,
    voided_at       DATETIME NULL,
    voided_by       INT UNSIGNED NULL,
    void_reason     VARCHAR(255) NULL,
    UNIQUE KEY uq_orders_no (order_no),
    KEY ix_orders_status_created (status, created_at),
    KEY ix_orders_completed (completed_at),
    KEY ix_orders_business_date (business_date, status),
    CONSTRAINT fk_orders_user FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS order_items (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    order_id      INT UNSIGNED NOT NULL,
    product_id    INT UNSIGNED NOT NULL,
    product_name  VARCHAR(150) NOT NULL,
    quantity      INT NOT NULL,
    unit_price    DECIMAL(10,2) NOT NULL,
    unit_cost     DECIMAL(10,2) NOT NULL DEFAULT 0,
    options_json  TEXT NULL,
    subtotal      DECIMAL(10,2) NOT NULL,
    KEY ix_items_order (order_id),
    KEY ix_items_product (product_id),
    CONSTRAINT fk_items_order FOREIGN KEY (order_id) REFERENCES orders (id) ON DELETE CASCADE,
    CONSTRAINT fk_items_product FOREIGN KEY (product_id) REFERENCES products (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS stock_movements (
    id             INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    branch_id      INT UNSIGNED NOT NULL DEFAULT 1,
    product_id     INT UNSIGNED NOT NULL,
    type           ENUM('receive','use','adjust','sell','void','count') NOT NULL,
    quantity       DECIMAL(12,2) NOT NULL,
    balance_after  DECIMAL(12,2) NOT NULL,
    note           VARCHAR(255) NULL,
    ref_order_id   INT UNSIGNED NULL,
    user_id        INT UNSIGNED NULL,
    created_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY ix_stock_product_created (product_id, created_at),
    CONSTRAINT fk_stock_product FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS settings (
    setting_key    VARCHAR(64) NOT NULL PRIMARY KEY,
    setting_value  TEXT NULL,
    updated_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS audit_log (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id     INT UNSIGNED NULL,
    station_id  INT UNSIGNED NULL,
    action      VARCHAR(50) NOT NULL,
    detail      TEXT NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY ix_audit_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- ตรวจนับสต็อก (เพิ่มใน schema v2)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stock_counts (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    branch_id     INT UNSIGNED NOT NULL DEFAULT 1,
    count_no      VARCHAR(20) NOT NULL,
    period        ENUM('due','daily','weekly','monthly','all') NOT NULL,
    status        ENUM('draft','completed','cancelled') NOT NULL DEFAULT 'draft',
    note          VARCHAR(255) NULL,
    created_by    INT UNSIGNED NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_by  INT UNSIGNED NULL,
    completed_at  DATETIME NULL,
    UNIQUE KEY uq_stock_counts_no (count_no),
    KEY ix_stock_counts_status (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS stock_count_items (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    count_id     INT UNSIGNED NOT NULL,
    product_id   INT UNSIGNED NOT NULL,
    system_qty   DECIMAL(12,2) NOT NULL,
    counted_qty  DECIMAL(12,2) NULL,
    unit_cost    DECIMAL(10,2) NOT NULL DEFAULT 0,
    note         VARCHAR(255) NULL,
    UNIQUE KEY uq_count_product (count_id, product_id),
    KEY ix_count_items_product (product_id),
    CONSTRAINT fk_count_items_count FOREIGN KEY (count_id) REFERENCES stock_counts (id) ON DELETE CASCADE,
    CONSTRAINT fk_count_items_product FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- ระบบปลั๊กอิน (Phase 3) — คีย์/รหัสลับไม่อยู่ในตารางเหล่านี้ (เก็บใน Windows Credential Manager)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS plugin_settings (
    plugin_id      VARCHAR(50) NOT NULL PRIMARY KEY,
    enabled        TINYINT(1) NOT NULL DEFAULT 0,
    tested_ok      TINYINT(1) NOT NULL DEFAULT 0,
    settings_json  TEXT NULL,
    updated_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS plugin_outbox (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    plugin_id     VARCHAR(50) NOT NULL,
    event         VARCHAR(50) NOT NULL,
    payload_json  MEDIUMTEXT NOT NULL,
    status        ENUM('pending','sent','failed','dead') NOT NULL DEFAULT 'pending',
    attempts      INT NOT NULL DEFAULT 0,
    next_try_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_error    VARCHAR(500) NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at       DATETIME NULL,
    KEY ix_outbox_due (status, next_try_at),
    KEY ix_outbox_plugin (plugin_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ai_usage (
    id             INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    plugin_id      VARCHAR(50) NOT NULL,
    model          VARCHAR(100) NOT NULL,
    purpose        VARCHAR(30) NOT NULL,
    input_tokens   INT NOT NULL DEFAULT 0,
    output_tokens  INT NOT NULL DEFAULT 0,
    created_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY ix_ai_usage (plugin_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- เครื่อง/จุดขาย (schema v3) — เผื่อใช้หลายเครื่องต่อ DB เดียว (ยังไม่มีหน้าจอจัดการ)
-- device_id สร้างอัตโนมัติครั้งแรกและเก็บใน config.ini ของแต่ละเครื่อง
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stations (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    branch_id     INT UNSIGNED NOT NULL DEFAULT 1,
    device_id     VARCHAR(64) NOT NULL,
    station_name  VARCHAR(100) NOT NULL,
    hostname      VARCHAR(100) NULL,
    app_version   VARCHAR(20) NULL,
    first_seen    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_stations_device (device_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- ใบกำกับภาษีเต็มรูป (schema v5)
-- ข้อมูลผู้ซื้อ/ผู้ขายเก็บเป็นสำเนา ณ วันออกใบ (แก้ข้อมูลลูกค้า/ร้านภายหลัง ใบเก่าไม่เปลี่ยน)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS customers (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name          VARCHAR(200) NOT NULL,
    branch        VARCHAR(60) NOT NULL DEFAULT 'สำนักงานใหญ่',
    tax_id        VARCHAR(20) NULL,
    address       VARCHAR(500) NULL,
    contact_name  VARCHAR(100) NULL,
    phone         VARCHAR(30) NULL,
    email         VARCHAR(120) NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY ix_customers_tax (tax_id),
    KEY ix_customers_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS doc_counters (
    doc_type      VARCHAR(10) NOT NULL,
    period        CHAR(4) NOT NULL,
    last_no       INT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY (doc_type, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tax_invoices (
    id             INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    invoice_no     VARCHAR(20) NOT NULL,
    order_id       INT UNSIGNED NOT NULL,
    customer_id    INT UNSIGNED NULL,
    station_id     INT UNSIGNED NULL,
    invoice_date   DATE NOT NULL,
    status         ENUM('issued','cancelled') NOT NULL DEFAULT 'issued',
    buyer_name     VARCHAR(200) NOT NULL,
    buyer_branch   VARCHAR(60) NOT NULL,
    buyer_tax_id   VARCHAR(20) NULL,
    buyer_address  VARCHAR(500) NULL,
    buyer_contact  VARCHAR(100) NULL,
    buyer_phone    VARCHAR(30) NULL,
    buyer_email    VARCHAR(120) NULL,
    seller_json    TEXT NOT NULL,
    reference      VARCHAR(60) NULL,
    note           VARCHAR(255) NULL,
    total          DECIMAL(10,2) NOT NULL,
    discount       DECIMAL(10,2) NOT NULL,
    grand_total    DECIMAL(10,2) NOT NULL,
    vat_rate       DECIMAL(5,2) NOT NULL,
    vat_amount     DECIMAL(10,2) NOT NULL,
    before_vat     DECIMAL(10,2) NOT NULL,
    replaces_id    INT UNSIGNED NULL,
    issued_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    issued_by      INT UNSIGNED NULL,
    cancelled_at   DATETIME NULL,
    cancelled_by   INT UNSIGNED NULL,
    cancel_reason  VARCHAR(255) NULL,
    UNIQUE KEY uq_tax_invoices_no (invoice_no),
    KEY ix_tax_invoices_order (order_id, status),
    KEY ix_tax_invoices_date (invoice_date),
    CONSTRAINT fk_tax_invoices_order FOREIGN KEY (order_id) REFERENCES orders (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
