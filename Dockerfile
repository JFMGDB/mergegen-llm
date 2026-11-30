# Reproduction image: the two Python environments of the published results, at their exact versions.
#   /opt/venv           Python 3.15.2: Claude runs, mining and analysis (docker/main.lock)
#   /opt/venv-mergegen  Python 3.10.22: MergeGen inference on CPU (docker/mergegen.lock + torch
#                       2.14.1 CPU; tokenizers 0.12.1 has no wheel for newer Python versions)
# Data, run folders and the course MergeGen folder live in /work, a folder mounted from the host.
# See REPRODUCING.md.
FROM python:3.10.22-slim-bookworm AS python310

FROM python:3.15.2-slim-bookworm

# git: mining and MergeGen's conflict representation (git merge-file); curl and bzip2: the dataset.
# The clones in /work belong to the host user, so git must accept any owner.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl bzip2 \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'

# Python 3.10 next to 3.15 (both official images are built the same way on Debian bookworm)
COPY --from=python310 /usr/local/bin/python3.10 /usr/local/bin/
COPY --from=python310 /usr/local/lib/libpython3.10.so.1.0 /usr/local/lib/
COPY --from=python310 /usr/local/lib/python3.10 /usr/local/lib/python3.10
RUN ldconfig

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY docker/main.lock docker/mergegen.lock /tmp/
RUN python3.15 -m venv /opt/venv \
 && /opt/venv/bin/pip install -r /tmp/main.lock
RUN python3.10 -m venv /opt/venv-mergegen \
 && /opt/venv-mergegen/bin/pip install --upgrade pip \
 && /opt/venv-mergegen/bin/pip install -r /tmp/mergegen.lock \
 && /opt/venv-mergegen/bin/pip install --no-deps torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu

WORKDIR /app
COPY . .

ENV PYTHON=/opt/venv/bin/python MERGEGEN_PYTHON=/opt/venv-mergegen/bin/python \
    WORK=/work HOME=/tmp PYTEST_ADDOPTS="-p no:cacheprovider"
ENTRYPOINT ["./reproduce.sh"]
CMD ["help"]
