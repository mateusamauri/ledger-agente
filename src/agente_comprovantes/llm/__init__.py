"""Adaptadores de modelo de linguagem.

O agente (agente.py) não sabe qual modelo está do outro lado. Cada adaptador oferece:

    cliente = criar_cliente("claude-haiku-5-5")      # ou "ollama:qwen2.5"
    conversa = cliente.nova_conversa(sistema, ferramentas, texto_inicial)
    turno = conversa.responder()                     # chama o modelo uma vez
    conversa.devolver([(id_chamada, nome, conteudo, erro), ...])   # resultados das ferramentas

As ferramentas são descritas uma vez, no formato do Anthropic (name, description, input_schema);
o adaptador do Ollama converte para o formato dele.
"""

from dataclasses import dataclass, field


@dataclass
class Chamada:
    """Uma chamada de ferramenta pedida pelo modelo."""

    id: str
    nome: str
    argumentos: dict


@dataclass
class Uso:
    """Tokens de uma resposta. cache_escrita/cache_leitura ficam em zero no Ollama."""

    entrada: int = 0
    saida: int = 0
    cache_escrita: int = 0
    cache_leitura: int = 0

    def somar(self, outro: "Uso") -> None:
        self.entrada += outro.entrada
        self.saida += outro.saida
        self.cache_escrita += outro.cache_escrita
        self.cache_leitura += outro.cache_leitura


@dataclass
class Turno:
    """O que o modelo devolveu numa chamada."""

    chamadas: list[Chamada] = field(default_factory=list)
    texto: str = ""
    parada: str = ""  # tool_use, end_turn, max_tokens, refusal...
    uso: Uso = field(default_factory=Uso)


class FalhaDoModelo(Exception):
    """Erro da API depois das novas tentativas, ou resposta inutilizável (recusa, corte)."""


def criar_cliente(modelo: str, **opcoes):
    if modelo.startswith("ollama:"):
        from .ollama import ClienteOllama

        return ClienteOllama(modelo.removeprefix("ollama:"), **opcoes)
    from .anthropic import ClienteAnthropic

    return ClienteAnthropic(modelo, **opcoes)
