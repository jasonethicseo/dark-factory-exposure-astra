FROM python:3.13-slim
WORKDIR /app
RUN mkdir /data && chown 65534:65534 /data
COPY server.py service.py store.py fleet.py validation.py versions.py dependencies.py planner.py history.py dashboard.html ./
ENV PORT=8080 EXPOSURE_DB=/data/exposure.db
USER 65534:65534
CMD ["python", "-B", "-u", "server.py"]
