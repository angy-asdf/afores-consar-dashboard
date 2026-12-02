USE afores;

CREATE TABLE afores (
    id INT PRIMARY KEY,
    codigo VARCHAR(40) NOT NULL UNIQUE,
    nombre_corto VARCHAR(80) NOT NULL,
    tipo_pension VARCHAR(20),
    activa BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE siefores (
    slug VARCHAR(40) PRIMARY KEY,
    nombre VARCHAR(120) NOT NULL,
    categoria VARCHAR(40)
);

CREATE TABLE comisiones (
    afore_codigo VARCHAR(40) NOT NULL,
    fecha DATE NOT NULL,
    comision_pct DOUBLE NOT NULL COMMENT 'Porcentaje anual sobre saldo administrado',
    PRIMARY KEY (afore_codigo, fecha)
);

CREATE TABLE rendimientos (
    afore_codigo VARCHAR(40) NOT NULL,
    siefore_slug VARCHAR(40) NOT NULL,
    plazo VARCHAR(20) NOT NULL,
    fecha DATE NOT NULL,
    rendimiento_pct DOUBLE NOT NULL COMMENT 'Porcentaje anualizado neto',
    PRIMARY KEY (afore_codigo, siefore_slug, plazo, fecha),
    INDEX idx_rend (siefore_slug, plazo, fecha)
);

CREATE TABLE fetch_log (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    ts DATETIME NOT NULL,
    componente VARCHAR(40) NOT NULL,
    detalle VARCHAR(255),
    filas INT NOT NULL DEFAULT 0
);
