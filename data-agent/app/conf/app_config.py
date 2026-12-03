"""Typed application config loaded from conf/app_config.yaml with env-var interpolation."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from omegaconf import OmegaConf

ROOT = Path(__file__).parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no extra dependency). 简易 .env 加载。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass
class File:
    enable: bool
    level: str
    path: str
    rotation: str
    retention: str


@dataclass
class Console:
    enable: bool
    level: str


@dataclass
class LoggingConfig:
    file: File
    console: Console


@dataclass
class DBConfig:
    host: str
    port: int
    user: str
    password: str
    database: str


@dataclass
class QdrantConfig:
    host: str
    port: int
    embedding_size: int
    collection: str = "data_agent_semantic"


@dataclass
class EmbeddingConfig:
    host: str
    port: int
    model: str


@dataclass
class ESConfig:
    host: str
    port: int
    index_name: str


@dataclass
class LLMConfig:
    model_name: str
    api_key: str
    base_url: str
    temperature: float = 0
    timeout_s: int = 60
    # Optional faster/cheaper model for question understanding and answer writing; planning and SQL keep
    # the main model. Empty = use the main model. 可选快模型：用于理解与解读，规划/SQL 仍用主模型。
    requests_per_second: float = 0  # client-side rate limit for rate-limited APIs (0 = off)
    fast_model_name: str = ""
    fast_base_url: str = ""
    fast_api_key: str = ""


@dataclass
class AuthConfig:
    # none: role/attributes come from the request (development only)
    # demo: /api/auth/demo-login issues tokens for the personas in conf/demo_users.yaml
    # jwt:  tokens from your identity provider; claim `data_access` = {domain: {role, attributes}}
    mode: str = "none"
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_audience: str = ""
    token_ttl_minutes: int = 480


@dataclass
class OpsConfig:
    audit_log: str = "logs/audit.jsonl"
    cache_ttl_s: int = 300
    cache_max_entries: int = 512
    review_db: str = "data/review.db"


@dataclass
class AgentConfig:
    domains_dir: str = "domains"
    default_domain: str = "ecommerce"
    retrieval_backend: str = "hybrid"
    warehouse_backend: str = "mysql"  # mysql | duckdb (offline demo with bundled synthetic data)
    max_rows: int = 1000
    max_correction_attempts: int = 2
    query_timeout_ms: int = 15000
    full_schema_column_threshold: int = 90
    history_turns: int = 6
    column_top_k: int = 15
    metric_top_k: int = 6
    value_top_k: int = 12
    example_top_k: int = 3
    vector_score_threshold: float = 0.5
    summarize: bool = True  # LLM-written answer; evaluation turns it off
    consistency_samples: int = 0  # extra independent planning samples for self-consistency (0 = off)


@dataclass
class AppConfig:
    logging: LoggingConfig
    db_meta: DBConfig
    db_dw: DBConfig
    qdrant: QdrantConfig
    embedding: EmbeddingConfig
    es: ESConfig
    llm: LLMConfig
    agent: AgentConfig = field(default_factory=AgentConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    ops: OpsConfig = field(default_factory=OpsConfig)

    @property
    def domains_path(self) -> Path:
        p = Path(self.agent.domains_dir)
        return p if p.is_absolute() else ROOT / p


_load_dotenv(ROOT / ".env")
config_file = ROOT / "conf" / "app_config.yaml"
app_config: AppConfig = OmegaConf.to_object(
    OmegaConf.merge(OmegaConf.structured(AppConfig), OmegaConf.load(config_file)))
