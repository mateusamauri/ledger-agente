"""Adaptador para a API da Anthropic (SDK oficial `anthropic`, tool use nativo, sem framework).

Conferido na documentação oficial em 14/12/2026 (SDK instalado: anthropic 2.20.0):
- Modelos: `claude-haiku-5-5` (nos 7.800) e `claude-sonnet-5-5` (comparação nos 260).
- O SDK 2.20.0 envia a versão de API 2026-10-21, que RECUSA `temperature`, `top_p` e `top_k`
  em qualquer modelo (erro 400). Por isso não há `temperature=0`: a variação fica contida pelo
  esquema estrito das ferramentas (`strict: true`, ação como enum) e pela trava final em código.
- Raciocínio: adaptativo (padrão no Haiku 5.5); a profundidade é controlada por `effort`.
- Novas tentativas com espera: o próprio SDK refaz 429, 5xx e erros de conexão com espera
  exponencial (`max_retries`). Esgotadas as tentativas, vira FalhaDoModelo e o agente escala.
- Cache de prompt: marcador no bloco de sistema. As ferramentas vêm antes do sistema no prompt,
  então um único marcador guarda ferramentas + sistema, que são iguais em todos os pedidos.
"""

import anthropic

from . import Chamada, FalhaDoModelo, Turno, Uso

# US$ por milhão de tokens (página de preços oficial, conferida em 14/12/2026).
# Haiku 5.5: preço para prompts de até 100 mil tokens (nossos pedidos ficam muito abaixo disso).
PRECOS = {
    "claude-haiku-5-5": {"entrada": 0.10, "saida": 0.50, "cache_escrita": 0.125, "cache_leitura": 0.01},
    "claude-sonnet-5-5": {"entrada": 2.00, "saida": 10.00, "cache_escrita": 2.50, "cache_leitura": 0.10},
}


def custo(modelo: str, uso: Uso) -> tuple[float, float]:
    """(custo real, custo se não houvesse cache), em US$. Sem preço conhecido -> (0, 0)."""
    p = PRECOS.get(modelo)
    if not p:
        return 0.0, 0.0
    real = (
        uso.entrada * p["entrada"]
        + uso.cache_escrita * p["cache_escrita"]
        + uso.cache_leitura * p["cache_leitura"]
        + uso.saida * p["saida"]
    ) / 1e6
    sem_cache = (
        (uso.entrada + uso.cache_escrita + uso.cache_leitura) * p["entrada"] + uso.saida * p["saida"]
    ) / 1e6
    return real, sem_cache


class SemCredencial(RuntimeError):
    """Configuração faltando. Interrompe a execução em vez de escalar todos os pedidos."""


class ClienteAnthropic:
    def __init__(self, modelo: str, esforco: str = "medium", max_tentativas: int = 5, max_tokens: int = 8000):
        self.modelo = modelo
        self.esforco = esforco
        self.max_tokens = max_tokens
        # A chave vem de ANTHROPIC_API_KEY (carregada do .env pelo script).
        self.api = anthropic.Anthropic(max_retries=max_tentativas, timeout=120.0)

    def nova_conversa(self, sistema: str, ferramentas: list[dict], texto: str) -> "ConversaAnthropic":
        return ConversaAnthropic(self, sistema, ferramentas, texto)

    def custo(self, uso: Uso) -> tuple[float, float]:
        return custo(self.modelo, uso)


class ConversaAnthropic:
    def __init__(self, cliente: ClienteAnthropic, sistema: str, ferramentas: list[dict], texto: str):
        self.cliente = cliente
        self.sistema = [{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}]
        self.ferramentas = [{**f, "strict": True} for f in ferramentas]
        self.mensagens = [{"role": "user", "content": texto}]

    def responder(self) -> Turno:
        try:
            resposta = self.cliente.api.messages.create(
                model=self.cliente.modelo,
                max_tokens=self.cliente.max_tokens,
                system=self.sistema,
                tools=self.ferramentas,
                tool_choice={"type": "auto"},
                output_config={"effort": self.cliente.esforco},
                messages=self.mensagens,
            )
        except TypeError as e:
            # sem credencial: para a execução inteira (não é falha de um pedido, não vira escalar)
            raise SemCredencial(
                "sem credencial da Anthropic: preencha ANTHROPIC_API_KEY no .env (veja .env.example)"
            ) from e
        except anthropic.APIStatusError as e:  # 4xx/5xx que sobraram depois das novas tentativas
            raise FalhaDoModelo(f"API {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:  # inclui timeout
            raise FalhaDoModelo(f"conexão: {e}") from e

        if resposta.stop_reason in ("refusal", "max_tokens"):
            raise FalhaDoModelo(f"resposta inutilizável (stop_reason={resposta.stop_reason})")

        # a resposta inteira volta para o histórico (inclui blocos de raciocínio e tool_use)
        self.mensagens.append({"role": "assistant", "content": resposta.content})
        u = resposta.usage
        return Turno(
            chamadas=[Chamada(b.id, b.name, dict(b.input)) for b in resposta.content if b.type == "tool_use"],
            texto="".join(b.text for b in resposta.content if b.type == "text"),
            parada=resposta.stop_reason,
            uso=Uso(
                entrada=u.input_tokens,
                saida=u.output_tokens,
                cache_escrita=u.cache_creation_input_tokens or 0,
                cache_leitura=u.cache_read_input_tokens or 0,
            ),
        )

    def devolver(self, resultados: list[tuple[str, str, str, bool]]) -> None:
        """Todos os resultados de um turno voltam numa única mensagem (regra do tool use)."""
        self.mensagens.append(
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": id_, "content": conteudo, "is_error": erro}
                    for id_, _nome, conteudo, erro in resultados
                ],
            }
        )

    def lembrar(self, texto: str) -> None:
        """Mensagem do sistema no meio da conversa (ex.: 'encerre com registrar_decisao')."""
        self.mensagens.append({"role": "user", "content": texto})
