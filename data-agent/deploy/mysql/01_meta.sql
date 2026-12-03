SET NAMES utf8mb4;
CREATE DATABASE IF NOT EXISTS meta DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
GRANT ALL PRIVILEGES ON meta.* TO 'askdata'@'%';
USE meta;

-- Metadata catalog synced from the domain packs + warehouse introspection.
-- 元数据目录：由领域包 YAML 与数仓探查结果同步而来（表、字段含类型与示例值、指标、角色）。
DROP TABLE IF EXISTS semantic_object;
CREATE TABLE semantic_object
(
    domain     VARCHAR(64)  NOT NULL COMMENT '数据域 / domain',
    kind       VARCHAR(16)  NOT NULL COMMENT 'table | column | metric | role',
    object_id  VARCHAR(191) NOT NULL COMMENT '对象编号，如 fact_order.order_amount',
    name       VARCHAR(128) NOT NULL COMMENT '名称',
    label_zh   VARCHAR(255) COMMENT '中文名',
    label_en   VARCHAR(255) COMMENT 'English label',
    payload    JSON         NOT NULL COMMENT '完整定义 / full definition',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (domain, kind, object_id)
);
