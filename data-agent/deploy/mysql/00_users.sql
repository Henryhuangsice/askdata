-- Accounts / 账号
-- askdata: metadata read/write (build script). agent_ro: read-only account used by the agent for warehouse queries.
-- askdata：元数据读写（构建脚本使用）；agent_ro：智能体查询数仓使用的只读账号。
CREATE USER IF NOT EXISTS 'agent_ro'@'%' IDENTIFIED BY 'AgentRo.123';
GRANT SELECT, SHOW VIEW ON dw.* TO 'agent_ro'@'%';
GRANT SELECT, SHOW VIEW ON dw_medical.* TO 'agent_ro'@'%';
GRANT SELECT, SHOW VIEW ON dw_finance.* TO 'agent_ro'@'%';
FLUSH PRIVILEGES;
