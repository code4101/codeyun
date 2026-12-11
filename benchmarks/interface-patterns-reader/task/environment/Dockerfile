# Task image: runtime + browser. The harness CLI is installed by the Harbor
# adapter at setup time, so this image stays agent-agnostic.
FROM node:22-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 chromium fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /task
COPY materials /task/materials
COPY source /task/source
RUN mkdir -p /task/output

CMD ["bash"]
