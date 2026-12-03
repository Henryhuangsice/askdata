from langchain_huggingface import HuggingFaceEndpointEmbeddings

from app.conf.app_config import EmbeddingConfig, app_config


class EmbeddingClientManager:
    """Text Embeddings Inference endpoint (bge-large-zh-v1.5 or bge-m3)."""

    def __init__(self, cfg: EmbeddingConfig):
        self.cfg = cfg
        self.client: HuggingFaceEndpointEmbeddings | None = None

    def init(self):
        self.client = HuggingFaceEndpointEmbeddings(model=f"http://{self.cfg.host}:{self.cfg.port}")


embedding_client_manager = EmbeddingClientManager(app_config.embedding)
