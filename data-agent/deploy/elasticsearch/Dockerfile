# Elasticsearch with the IK Chinese analyzer / 带 IK 中文分词的 Elasticsearch
# Override IK_PLUGIN with a local file (file:///tmp/ik.zip after COPY) when building offline.
FROM elasticsearch:8.19.10
ARG IK_PLUGIN=https://get.infini.cloud/elasticsearch/analysis-ik/8.19.10
RUN /usr/share/elasticsearch/bin/elasticsearch-plugin install --batch "$IK_PLUGIN"
