# Imagem do agente de comprovantes. Dados entram por volume; a chave da API só por variável de ambiente.
#   docker build -t agente-comprovantes .
#   docker run --rm -v "$PWD/data:/app/data" agente-comprovantes atualizar
#   docker run --rm -v "$PWD/data:/app/data" -v "$PWD/saida:/app/saida" \
#       -e ANTHROPIC_API_KEY -e MODELO=claude-haiku-5-5 agente-comprovantes lote
#   docker run --rm -p 8501:8501 -v "$PWD/data:/app/data" -v "$PWD/saida:/app/saida" agente-comprovantes chat
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN uv pip install --system --no-cache ".[demo]"

COPY scripts ./scripts
COPY .streamlit ./.streamlit
COPY docker/entrypoint.sh /usr/local/bin/entrypoint
RUN chmod +x /usr/local/bin/entrypoint && useradd --create-home agente && mkdir -p data saida \
    && chown agente data saida
USER agente

# padrões; todos podem ser trocados com -e
ENV PYTHONUNBUFFERED=1 \
    ENTRADA_PAGAMENTOS=/app/data/base_candidato/comprovantes \
    CADASTRO=/app/data/base_candidato/centros_de_custo.xlsx \
    PASTA_PROCESSADO=/app/data/processado

EXPOSE 8501
VOLUME ["/app/data", "/app/saida"]
ENTRYPOINT ["entrypoint"]
CMD ["atualizar"]
