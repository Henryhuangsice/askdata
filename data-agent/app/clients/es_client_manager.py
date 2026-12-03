from elasticsearch import AsyncElasticsearch

from app.conf.app_config import ESConfig, app_config


class ESClientManager:
    def __init__(self, cfg: ESConfig):
        self.cfg = cfg
        self.client: AsyncElasticsearch | None = None

    def init(self):
        self.client = AsyncElasticsearch(hosts=[f"http://{self.cfg.host}:{self.cfg.port}"])

    async def close(self):
        if self.client:
            await self.client.close()


es_client_manager = ESClientManager(app_config.es)
