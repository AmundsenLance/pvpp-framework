# Productive Value–Productive Power (PV-PP) framework, Governor 1.0 Beta (0.9.0b2), Build 2.3.271: container check. Author-run, non-independent. Reference test values only.
# Two targets; ALWAYS name one with --target:
#   beta  the Beta as an operator installs it: Python, the hash-pinned dependencies (--require-hashes --only-binary=:all:), then the wheel with --no-deps. Runs as uid 10001
#         (`pvpp`). A second user, uid 10002 (`stranger`), exists only to be the wrong peer. No test code, no source tree.
#   test  the beta image plus pytest (hash-pinned), the exported public tree (/opt/pvpp-tree) and the driver. Test-only.
# Build context = this folder with ctx/ beside it (made by make_context.sh): ctx/dist/<wheel>, ctx/requirements-beta.txt, ctx/tree/ (the exported public tree).
ARG PY_TAG=3.12.14-slim
FROM python:${PY_TAG} AS beta
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY ctx/requirements-beta.txt /tmp/req/requirements-beta.txt
RUN pip install --require-hashes --only-binary=:all: -r /tmp/req/requirements-beta.txt
COPY ctx/dist/ /tmp/dist/
RUN pip install --no-deps /tmp/dist/pvpp_governor-0.9.0b2-py3-none-any.whl && mkdir -p /opt/pvpp-release && cp /tmp/req/requirements-beta.txt /tmp/dist/*.whl /opt/pvpp-release/ && rm -rf /tmp/req /tmp/dist
RUN groupadd --gid 10001 pvpp && useradd --uid 10001 --gid pvpp --create-home --shell /usr/sbin/nologin pvpp \
 && groupadd --gid 10002 stranger && useradd --uid 10002 --gid stranger --no-create-home --shell /usr/sbin/nologin stranger \
 && mkdir -p /work/data && chown -R pvpp:pvpp /work && chmod 0755 /work
USER 10001:10001
WORKDIR /work
CMD ["python", "-c", "import pvpp_governor_gate, pvpp_mcp_connector, pvpp_beta_kit; print('imports ok')"]

FROM beta AS test
USER root
COPY requirements-test.txt /tmp/req/requirements-test.txt
RUN pip install --require-hashes --only-binary=:all: -r /tmp/req/requirements-test.txt && rm -rf /tmp/req
COPY ctx/tree/ /opt/pvpp-tree/
COPY container_driver.py /opt/pvpp-test/container_driver.py
RUN chmod -R u=rwX,go=rX,go-w /opt/pvpp-tree /opt/pvpp-test && chown -R pvpp:pvpp /opt/pvpp-tree
USER 10001:10001
ENTRYPOINT ["python", "/opt/pvpp-test/container_driver.py"]
CMD ["env"]
