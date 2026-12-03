from qdrant_client import AsyncQdrantClient

from app.conf.app_config import QdrantConfig, app_config


class QdrantClientManager:
    def __init__(self, cfg: QdrantConfig):
        self.cfg = cfg
        self.client: AsyncQdrantClient | None = None

    def init(self):
        self.client = AsyncQdrantClient(url=f"http://{self.cfg.host}:{self.cfg.port}")

    async def close(self):
        if self.client:
            await self.client.close()


qdrant_client_manager = QdrantClientManager(app_config.qdrant)
