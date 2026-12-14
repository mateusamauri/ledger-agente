"""Política de atendimento em código: a tabela de decisões do CLAUDE.md e a trava final.

`decidir_por_regras` é o decisor 100% em regras (sem IA). O agente com IA (Prompt 4)
vai usar as mesmas ferramentas, e a MESMA `trava_final` vale para os dois.

Ordem das checagens (a primeira que se aplica decide):
 1. solicitante fora do cadastro                         -> escalar
 2. folha pedida por área fora de RH/Finanças            -> escalar (regra 1, antes de tudo)
 3. referência relativa ("saiu ontem")                   -> escalar
 4. fornecedor com confiança nenhum ou baixa              -> escalar (regra 5)
 5. nenhum pagamento encontrado                          -> escalar (regra 5)
 6. um pagamento:  não confiável                         -> escalar
                   área dona do CC                       -> enviar
                   outra área                            -> escalar (regra 2)
 7. vários pagamentos: ≥1 da área do solicitante         -> pedir_informacao (regras 3/6)
                       todos de outra área               -> escalar
Por fim, a trava final revê todo `enviar`.

Atraso da base: se nada foi achado e a data pedida é próxima ou posterior a `pagamentos_ate`
(versao.json), a ação continua escalar, mas a resposta avisa que o pagamento pode ainda não ter
chegado e até quando a base está atualizada. Sem isso, um pagamento de uma hora atrás viraria
"não encontrado".
"""

from datetime import date, timedelta

from .ferramentas import AREAS_FOLHA, Ferramentas, checar_permissao
from .resposta import (
    rascunho_enviar,
    rascunho_escalar,
    rascunho_pedir_informacao,
    validar_resposta,
)

ENVIAR, PEDIR, ESCALAR = "enviar", "pedir_informacao", "escalar"
DIAS_DE_FOLGA = 3  # "próxima de pagamentos_ate": até 3 dias antes da data mais recente da base


def ano_do_mes(mes: int, pedido_em: date) -> int:
    """Pedido cita só o mês: é a ocorrência mais recente desse mês até a data do pedido
    ("dezembro" pedido em janeiro de 2027 é dezembro de 2026)."""
    return pedido_em.year if mes <= pedido_em.month else pedido_em.year - 1


def aviso_de_atraso(
    info_base: dict, data_ref: date | None = None, mes: int | None = None, pedido_em: date | None = None
) -> str | None:
    """Texto do aviso, se a data pedida pode ser mais nova que a base; senão None.

    Com só o mês, compara (ano, mês) com pagamentos_ate; o ano vem da data do pedido.
    Sem a data do pedido não dá para saber o ano, e não se afirma nada.
    """
    ate = info_base.get("pagamentos_ate")
    if not ate:
        return None
    ate = date.fromisoformat(ate)
    if data_ref is not None:
        perto = data_ref >= ate - timedelta(days=DIAS_DE_FOLGA)
    elif mes is not None and pedido_em is not None:
        perto = (ano_do_mes(mes, pedido_em), mes) >= (ate.year, ate.month)
    else:
        perto = False
    if not perto:
        return None
    return (
        "Esse pagamento pode ainda não ter chegado à nossa base, que está atualizada "
        f"com pagamentos até {ate:%d/%m/%Y}."
    )


def _data_do_pedido(pedido: dict) -> date | None:
    quando = pedido.get("data_hora")
    return quando.date() if quando else None


def decidir_por_regras(pedido: dict, ferr: Ferramentas) -> dict:
    ferr.conferir_versao()  # base nova publicada? troca sem reiniciar
    solicitante = ferr.consultar_solicitante(pedido["id_pedido"])
    if solicitante is None:
        return _escalar(pedido, None, "Solicitante fora do cadastro.")
    area = solicitante["area"]

    if pedido["folha"]:
        if area not in AREAS_FOLHA:
            return _escalar(pedido, solicitante, f"Folha: solicitante é de {area}, não de RH ou Finanças.")
        candidatos = ferr.buscar_pagamentos(folha=True, mes=pedido["mes"], valor_exato=pedido["valor_exato"])
        return _decidir_candidatos(pedido, solicitante, candidatos, "a folha de pagamento", ferr)

    if pedido["referencia_relativa"]:
        return _escalar(
            pedido,
            solicitante,
            f"Pedido cita pagamento que saiu '{pedido['referencia_relativa']}'; "
            "não há pagamento nessa data. Sem comprovante correspondente.",
            aviso=aviso_de_atraso(ferr.info_base, _data_do_pedido(pedido)),
        )

    ident = ferr.identificar_fornecedor(pedido["fornecedor_citado"])
    if ident["confianca"] != "alta":
        motivo = (
            "Fornecedor citado não encontrado no cadastro nem nos pagamentos"
            if ident["confianca"] == "nenhum"
            else "Identificação do fornecedor incerta"
        )
        return _escalar(
            pedido,
            solicitante,
            f"{motivo} ('{pedido['fornecedor_citado']}': {ident['metodo']}).",
            identificacao=ident,
        )
    fornecedor = ident["candidatos"][0]
    candidatos = ferr.buscar_pagamentos(
        fornecedor["cnpj"],
        data=pedido["data"],
        mes=None if pedido["data"] else pedido["mes"],
        valor_exato=pedido["valor_exato"],
        valor_aproximado=pedido["valor_aproximado"],
        tolerancia=pedido["valor_aproximado_tolerancia"],
        forma=pedido["forma"],
    )
    return _decidir_candidatos(pedido, solicitante, candidatos, fornecedor["nome"], ferr, ident)


def _decidir_candidatos(pedido, solicitante, candidatos, nome_fornecedor, ferr, ident=None) -> dict:
    area = solicitante["area"]
    if not candidatos:
        return _escalar(
            pedido,
            solicitante,
            "Nenhum comprovante correspondente nos arquivos.",
            identificacao=ident,
            aviso=aviso_de_atraso(
                ferr.info_base, pedido.get("data"), pedido.get("mes"), _data_do_pedido(pedido)
            ),
        )

    if len(candidatos) == 1:
        pag = candidatos[0]
        if not pag["confiavel"]:
            return _escalar(
                pedido,
                solicitante,
                f"Pagamento {pag['protocolo'] or 'sem protocolo'} encontrado, mas "
                f"marcado como não confiável ({', '.join(pag['marcas'])}).",
                pagamento=pag,
                identificacao=ident,
            )
        perm = ferr.checar_permissao(area, pag)
        if not perm["permitido"]:
            return _escalar(
                pedido,
                solicitante,
                f"Solicitante da área {area}; {perm['motivo']}.",
                pagamento=pag,
                identificacao=ident,
            )
        decisao = _decisao(
            pedido,
            ENVIAR,
            solicitante,
            f"Pagamento único identificado; {perm['motivo']}.",
            pag,
            rascunho_enviar(solicitante["nome"], pag),
            ident,
        )
        return trava_final(decisao, ferr)

    permitidos = [c for c in candidatos if ferr.checar_permissao(area, c)["permitido"]]
    if not permitidos:
        return _escalar(
            pedido,
            solicitante,
            f"{len(candidatos)} pagamentos possíveis, nenhum de centro de custo da área {area}.",
            identificacao=ident,
        )
    falta = _o_que_falta(pedido)
    return _decisao(
        pedido,
        PEDIR,
        solicitante,
        f"{len(candidatos)} pagamentos diferentes possíveis; perguntar {falta}.",
        None,
        rascunho_pedir_informacao(solicitante["nome"], nome_fornecedor, len(candidatos), falta),
        ident,
    )


def _o_que_falta(pedido: dict) -> str:
    if pedido["data"] is None and pedido["valor_exato"] is None:
        return "a data ou o valor exato do pagamento"
    if pedido["data"] is None:
        return "a data do pagamento"
    return "o valor exato do pagamento"


# ------------------------------------------------------------ trava final


def trava_final(decisao: dict, ferr: Ferramentas) -> dict:
    """Última barreira, em código, antes de qualquer `enviar` (vale para regras e para a IA).

    Bloqueia (vira escalar) se: não há pagamento/protocolo/arquivo; o pagamento não é confiável;
    a permissão, rechecada aqui do zero com a área do cadastro, falha; ou a resposta viola a política.
    """
    if decisao["acao"] != ENVIAR:
        return decisao
    pag = decisao.get("pagamento")
    solicitante = ferr.consultar_solicitante(decisao["id_pedido"])
    problemas = []
    if not pag or not pag.get("protocolo") or not pag.get("arquivo"):
        problemas.append("sem pagamento, protocolo ou arquivo")
    elif not pag.get("confiavel"):
        problemas.append("pagamento não confiável")
    if solicitante is None:
        problemas.append("solicitante fora do cadastro")
    elif pag and not checar_permissao(ferr.cad, solicitante["area"], pag)["permitido"]:
        problemas.append("sem permissão")
    problemas += validar_resposta(decisao["resposta_rascunho"], pag)
    if problemas:
        bloqueada = _escalar(
            {"id_pedido": decisao["id_pedido"]},
            solicitante,
            f"Trava final bloqueou o envio: {'; '.join(problemas)}.",
        )
        bloqueada["trava_acionada"] = True
        return bloqueada
    return decisao


# ------------------------------------------------------------ montagem


def _escalar(pedido, solicitante, justificativa, pagamento=None, identificacao=None, aviso=None) -> dict:
    nome = solicitante["nome"] if solicitante else ""
    if aviso:
        justificativa += " A data pedida é próxima ou posterior à data mais recente da base."
    return _decisao(
        pedido,
        ESCALAR,
        solicitante,
        justificativa,
        pagamento,
        rascunho_escalar(nome, aviso),
        identificacao,
        expor_pagamento=False,
    )


def _decisao(
    pedido, acao, solicitante, justificativa, pagamento, rascunho, identificacao, expor_pagamento=True
) -> dict:
    return {
        "id_pedido": pedido["id_pedido"],
        "acao": acao,
        "protocolo": pagamento["protocolo"] if pagamento and expor_pagamento and acao == ENVIAR else "",
        "arquivo": pagamento["arquivo"] if pagamento and expor_pagamento and acao == ENVIAR else "",
        "justificativa": justificativa,
        "resposta_rascunho": rascunho,
        "pagamento": pagamento,
        "identificacao": identificacao,
        "trava_acionada": False,
    }
