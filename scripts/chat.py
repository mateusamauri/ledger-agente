"""Ledger em modo conversa: a pessoa pede o comprovante no chat e o agente resolve na hora.

Uso:
    streamlit run scripts/chat.py

Variáveis (todas opcionais):
    PASTA_PROCESSADO   base publicada (padrão: data/processado)
    CADASTRO           cadastro, se o registrado no versao.json não existir mais
    PASTA_SAIDA        onde gravar rastros_chat.jsonl e fila_humana.csv (padrão: saida/)
    ANTHROPIC_API_KEY  habilita o motor Claude; fica só no servidor, nunca vai à tela
    MODELO, OLLAMA_HOST  como no modo em lote
    LEDGER_VISAO_FINANCEIRO=1  oferece o interruptor do "Como decidi" (visão do financeiro).
                       Sem ela, o "Como decidi" nunca aparece. Em produção, essa visão viria do
                       perfil do login (SSO), só para o time financeiro; a variável é a versão da demo.

Esta tela só desenha. Toda a lógica está em agente_comprovantes/chat.py, que chama a mesma
decisão do lote, com a mesma trava final.
"""

import os
import sys
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes import chat  # noqa: E402
from agente_comprovantes.llm import criar_cliente  # noqa: E402
from agente_comprovantes.politica import ENVIAR, ESCALAR, PEDIR  # noqa: E402

load_dotenv(RAIZ / ".env")
PASTA_PROCESSADO = Path(os.getenv("PASTA_PROCESSADO", RAIZ / "data" / "processado"))
CADASTRO = Path(os.getenv("CADASTRO", RAIZ / "data" / "base_candidato" / "centros_de_custo.xlsx"))
PASTA_SAIDA = Path(os.getenv("PASTA_SAIDA", RAIZ / "saida"))
# decidido por quem inicia o servidor, nunca por quem usa o chat
VISAO_FINANCEIRO = os.getenv("LEDGER_VISAO_FINANCEIRO", "").strip() == "1"

ROTULO_ACAO = {
    ENVIAR: "✅ Comprovante enviado",
    PEDIR: "❓ Preciso de uma informação",
    ESCALAR: "➡️ Encaminhado ao financeiro",
}


@st.cache_resource(show_spinner="Abrindo a base de pagamentos…")
def abrir_base(pasta: str, cadastro: str):
    return chat.abrir_ferramentas(Path(pasta), Path(cadastro))


@st.cache_data(ttl=30, show_spinner=False)
def motores_agora() -> list:
    """Quais motores estão de pé. Revisto a cada 30 s (o Ollama pode subir com o chat aberto)."""
    return chat.motores()


@st.cache_resource
def cliente_do_modelo(modelo: str):
    return criar_cliente(modelo)


def visao(decisao: dict, motor: chat.Motor) -> dict:
    """O que a tela guarda de cada decisão (já mascarado), para redesenhar a conversa."""
    r = decisao["rastro"]
    return {
        "acao": decisao["acao"],
        "resposta": chat.mascarar(decisao["resposta_rascunho"]),
        "cartao": chat.cartao(decisao),
        "passos": chat.passos(r),
        "justificativa": chat.mascarar(decisao["justificativa"]),
        "trava": decisao["trava_acionada"],
        "falha": r.get("falha"),
        "motor": motor.rotulo,
        "segundos": r.get("segundos"),
        "custo": r.get("custo_usd") or 0.0,
        "volta": r.get("volta"),
        "versao_base": r.get("versao_base"),
    }


def desenhar_resposta(v: dict, visao_interna: bool) -> None:
    """O que a pessoa vê: a ação, o texto e, no envio, o cartão. O "Como decidi" é visão interna:
    mostra o que a busca encontrou (inclusive pagamentos que a pessoa não pode ver), então só
    aparece com o interruptor do financeiro ligado."""
    st.markdown(f"**{ROTULO_ACAO[v['acao']]}**")
    st.markdown(v["resposta"].replace("\n", "  \n"))
    if v["cartao"]:
        c = v["cartao"]
        with st.container(border=True):
            st.markdown(f"**{c['fornecedor']}**  \nProtocolo `{c['protocolo']}`")
            a, b, d = st.columns(3)
            a.metric("Data", c["data"])
            b.metric("Valor", c["valor"])
            d.metric("Conta de destino", c["conta"])
            st.caption(f"Arquivo de origem: {c['arquivo']}")
    if v["acao"] == ESCALAR:
        st.caption("Registrado na fila do time financeiro.")
    if not visao_interna:
        return
    with st.expander("Como decidi"):
        if v["falha"]:
            st.warning(f"O motor falhou ({v['falha']}). Por segurança, o pedido foi escalado.")
        custo = f"US$ {v['custo']:.4f}" if v["custo"] else "sem custo de API"
        st.caption(
            f"Motor: {v['motor']} · {v['segundos']} s · {custo} · "
            f"volta {v['volta']} · base {v['versao_base']}"
        )
        if v["trava"]:
            st.error("Trava final: AGIU. O envio foi bloqueado e virou escalar.")
        else:
            st.caption("Trava final: conferiu e não precisou agir.")
        for p in v["passos"]:
            st.markdown(f"**{p['n']}. {p['ferramenta']}** `{p['argumentos']}`  \n→ {p['resumo']}")
        st.caption(f"Justificativa interna: {v['justificativa']}")


# ------------------------------------------------------------ página

st.set_page_config(page_title="Ledger — comprovantes", page_icon="🧾")

try:
    ferr = abrir_base(str(PASTA_PROCESSADO), str(CADASTRO))
except FileNotFoundError as e:
    st.error(f"Não consegui abrir a base: {e}.")
    st.markdown(
        "Monte a base com `python scripts/atualizar_base.py`, ou rode "
        "`python scripts/demo_dado_novo.py` para uma base de demonstração."
    )
    st.stop()
ferr.conferir_versao()  # base nova publicada com o chat aberto? passa a valer agora

estado = st.session_state
estado.setdefault("historico", [])

with st.sidebar:
    st.header("Ledger")
    pessoas = chat.solicitantes(ferr)
    pessoa = st.selectbox(
        "Entrar como",
        pessoas,
        format_func=lambda s: f"{s['nome']} · {s['area']}",
        help="Na demonstração, escolher a pessoa simula o login (SSO). A área vem sempre do cadastro.",
    )
    st.caption(f"Área (do cadastro): **{pessoa['area']}**")

    lista = motores_agora()
    disponiveis = [m for m in lista if m.disponivel]
    padrao = chat.motor_padrao(lista)
    motor = st.radio(
        "Motor de decisão",
        disponiveis,
        index=disponiveis.index(padrao),
        format_func=lambda m: m.rotulo,
    )
    for m in lista:
        if not m.disponivel:
            st.caption(f"⚠️ {m.rotulo}: indisponível, {m.aviso}.")
    visao_interna = VISAO_FINANCEIRO and st.toggle(
        'Mostrar "Como decidi" (visão do financeiro)',
        value=False,
        help="Mostra as ferramentas chamadas e o que a busca encontrou, inclusive pagamentos que a pessoa "
        "não pode ver. Em produção, só o financeiro tem esta visão.",
    )
    if st.button("Nova conversa"):
        estado.historico = []
        estado.pop("conversa", None)
        st.rerun()

if estado.get("email") != pessoa["email"]:  # trocou de pessoa: conversa nova
    estado.email = pessoa["email"]
    estado.historico = []
    estado.pop("conversa", None)

st.title("Ledger")
st.caption(
    "Peça um comprovante de pagamento. O Ledger envia, pergunta o que falta ou encaminha ao financeiro."
)

for item in estado.historico:
    with st.chat_message("user" if item["papel"] == "pessoa" else "assistant"):
        if item["papel"] == "pessoa":
            st.markdown(item["texto"])
        else:
            desenhar_resposta(item["visao"], visao_interna)
            if item["visao"]["acao"] != PEDIR:
                st.caption("Atendimento encerrado. Escreva um novo pedido para começar outro.")

st.caption(chat.rodape(ferr.info_base))

conversa = estado.get("conversa")
aguardando = conversa is not None and not conversa.encerrada
mensagem = st.chat_input(
    "Responda à pergunta acima…" if aguardando else "Ex.: preciso do comprovante do pagamento de 25/11 da …",
    max_chars=chat.MAX_CARACTERES,
)
if mensagem:
    try:
        texto = chat.validar_mensagem(mensagem)
    except chat.MensagemInvalida as e:
        st.warning(str(e))
        st.stop()
    if not aguardando:
        conversa = estado.conversa = chat.Conversa(pessoa["email"])
    estado.historico.append({"papel": "pessoa", "texto": chat.mascarar(texto)})
    cliente = None
    if motor.id != chat.REGRAS:
        try:
            cliente = cliente_do_modelo(motor.modelo)
        except Exception as e:  # pacote ausente, configuração errada: avisa sem quebrar
            st.warning(f"Não consegui iniciar o motor {motor.rotulo}: {e}. Use o motor de regras.")
            estado.historico.pop()
            st.stop()
    with st.spinner("Consultando a base…"):
        decisao = chat.atender(conversa, texto, ferr, motor, cliente)
    chat.registrar(decisao, PASTA_SAIDA)
    estado.historico.append({"papel": "ledger", "visao": visao(decisao, motor)})
    st.rerun()
