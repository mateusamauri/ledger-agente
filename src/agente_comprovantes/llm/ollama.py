"""Adaptador para modelos locais via Ollama (o dado não sai da máquina).

Instalação: `pip install -e .[local]` e o Ollama rodando (`ollama pull qwen2.5`).
Formato conferido na documentação oficial (docs.ollama.com/capabilities/tool-calling):
ferramentas como {"type": "function", "function": {name, description, parameters}};
chamadas em `message.tool_calls[i].function.name/arguments`; resultados como mensagens
{"role": "tool", "tool_name": ..., "content": str}.
Aqui `temperature=0` é aceito (opção do Ollama). Não há cache de prompt nem custo por token.

Atenção: não testado contra um Ollama real nesta máquina (não está instalado).
"""

import os

from . import Chamada, FalhaDoModelo, Turno, Uso


class ClienteOllama:
    def __init__(self, modelo: str, **_ignorado):
        try:
            import ollama
        except ImportError as e:  # dependência opcional
            raise RuntimeError("instale o extra 'local': pip install -e .[local]") from e
        self.modelo = modelo
        self._ollama = ollama
        self.api = ollama.Client(host=os.getenv("OLLAMA_HOST", "http://localhost:11434"))

    def nova_conversa(self, sistema: str, ferramentas: list[dict], texto: str) -> "ConversaOllama":
        return ConversaOllama(self, sistema, ferramentas, texto)

    def custo(self, uso: Uso) -> tuple[float, float]:
        return 0.0, 0.0  # roda local


class ConversaOllama:
    def __init__(self, cliente: ClienteOllama, sistema: str, ferramentas: list[dict], texto: str):
        self.cliente = cliente
        self.ferramentas = [
            {
                "type": "function",
                "function": {
                    "name": f["name"],
                    "description": f["description"],
                    "parameters": f["input_schema"],
                },
            }
            for f in ferramentas
        ]
        self.mensagens = [{"role": "system", "content": sistema}, {"role": "user", "content": texto}]
        self._contador = 0

    def responder(self) -> Turno:
        try:
            resposta = self.cliente.api.chat(
                model=self.cliente.modelo,
                messages=self.mensagens,
                tools=self.ferramentas,
                options={"temperature": 0},
            )
        except (self.cliente._ollama.ResponseError, ConnectionError) as e:
            raise FalhaDoModelo(f"ollama: {e}") from e
        msg = resposta.message
        self.mensagens.append(msg)
        chamadas = []
        for c in msg.tool_calls or []:
            self._contador += 1  # o Ollama não dá id às chamadas; criamos um
            chamadas.append(Chamada(f"o{self._contador}", c.function.name, dict(c.function.arguments)))
        return Turno(
            chamadas=chamadas,
            texto=msg.content or "",
            parada="tool_use" if chamadas else "end_turn",
            uso=Uso(entrada=resposta.prompt_eval_count or 0, saida=resposta.eval_count or 0),
        )

    def devolver(self, resultados: list[tuple[str, str, str, bool]]) -> None:
        for _id, nome, conteudo, _erro in resultados:
            self.mensagens.append({"role": "tool", "tool_name": nome, "content": conteudo})

    def lembrar(self, texto: str) -> None:
        self.mensagens.append({"role": "user", "content": texto})
