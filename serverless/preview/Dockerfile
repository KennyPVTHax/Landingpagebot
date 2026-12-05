FROM python:3.12-slim
WORKDIR /app
COPY index.html serve.py ./
USER 65532:65532
ENV PYTHONUNBUFFERED=1
CMD ["python", "serve.py"]
