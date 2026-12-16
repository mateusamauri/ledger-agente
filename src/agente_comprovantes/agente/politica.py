"""Política de atendimento em código: a tabela de decisões e a trava final
(ver README, seção Decisões de política).

`decidir_por_regras` é o decisor 100% em regras (sem IA). O agente com IA (Prompt 4)
vai usar as mesmas ferramentas, e a MESMA `trava_final` vale para os dois.

Ordem das checagens (a primeira que se aplica decide):
 1. solicitante fora do cadastro                         -> escalar
 2. folha pedida por área fora de RH/Finanças            -> escalar (regra 1, antes de tudo)
 3. referência relativa ("saiu ontem")                   -> escalar
 3a. vários comprovantes de uma vez                      -> pedir_informacao (um por pedido: qual?)
 3b. protocolo citado ("PAG-2026-000123")                -> busca pelo protocolo (passo 5 em diante)
 4. fornecedor ambíguo ("Praça Logística": ME, Ltda, S.A.) -> pedir_informacao (qual deles?)
    fornecedor com confiança nenhum ou baixa              -> escalar (regra 5)
 5. nenhum pagamento encontrado                          -> escalar (regra 5)
 6. um pagamento:  não confiável                         -> escalar
                   área dona do CC                       -> enviar
                   outra área                            -> escalar (regra 2)
 7. vários pagamentos: ≥1 da área do solicitante         -> pedir_informacao (regras 3/6)
                       todos de outra área               -> escalar
Por fim, a trava final revê todo `enviar`.

Texto ao solicitante quando escala (`resposta_de_escalar`): depende SÓ do pedido (texto e data),
do cadastro e de regras públicas, nunca do resultado da busca. Senão a diferença entre duas
respostas revelaria se um pagamento existe. Motivos explicáveis, todos decididos antes da busca:
folha fora de RH/Finanças, "ontem" sem data, fornecedor fora do cadastro (e, no chat, o limite de
voltas). Todo o resto (não achou, outra área, não confiável, conflito, trava, falha) recebe o mesmo
texto de conferência. A justificativa interna continua detalhada.

Atraso da base: se a data (ou o mês) pedida é próxima ou posterior a `pagamentos_ate`
(versao.json), a resposta de escalar avisa que o pagamento pode ainda não ter chegado. O aviso
depende só da data pedida: aparece achando ou não o pagamento.
"""

import re
from datetime import date, timedelta

from ..tratamento.normalizacao import chave_nome
from .ferramentas import AREAS_FOLHA, Ferramentas, checar_permissao
from .pedidos import campos_de
from .resposta import (
    rascunho_enviar,
    rascunho_escalar,
    rascunho_pedir_informacao,
    rascunho_um_por_pedido,
    validar_resposta,
    validar_sem_detalhes,
)

ENVIAR, PEDIR, ESCALAR = "enviar", "pedir_informacao", "escalar"
MAX_NOMES_NA_PERGUNTA = 5  # fornecedor ambíguo: até 5 nomes do cadastro na pergunta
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


# ------------------------------------------------------------ texto ao solicitante quando escala


def campos_do_pedido(pedido: dict) -> dict:
    """Os campos lidos do texto do pedido: os já extraídos (decisor por regras) ou extraídos agora."""
    return pedido if "fornecedor_citado" in pedido else campos_de(pedido)


def motivo_publico(campos: dict, area: str | None, ferr: Ferramentas) -> str | None:
    """O motivo que pode ser explicado, decidido só com o pedido e o cadastro (nunca com a busca).
    None quando o motivo depende dos pagamentos: aí vale o texto único de conferência."""
    if campos.get("folha"):
        return "folha" if area not in AREAS_FOLHA else None
    if campos.get("referencia_relativa"):
        return "referencia_relativa"
    # só quando o cadastro não tem nada parecido: na zona cinzenta ("Litoral" x "Litoral
    # Comunicação S.A.") o agente pode ter achado o fornecedor, e o texto seria falso
    nome = campos.get("fornecedor_citado")
    if nome and ferr.identificar_fornecedor(nome, so_cadastro=True)["confianca"] == "nenhum":
        return "fornecedor"
    return None


def aviso_do_pedido(campos: dict, info_base: dict, pedido_em: date | None) -> str | None:
    """Aviso de atraso pela data (ou mês) pedida, sem olhar se o pagamento foi achado."""
    if campos.get("referencia_relativa"):
        return aviso_de_atraso(info_base, pedido_em)
    return aviso_de_atraso(info_base, campos.get("data"), campos.get("mes"), pedido_em)


def resposta_de_escalar(
    pedido: dict, solicitante: dict | None, ferr: Ferramentas, motivo: str | None = None
) -> str:
    """Texto ao solicitante para QUALQUER escalar (regras, IA, trava, falha, chat).

    Entradas permitidas: o texto e a data do pedido, a área do cadastro, o cadastro de fornecedores
    e `pagamentos_ate`. `motivo` força um motivo da lista (o chat usa "limite_voltas")."""
    campos = campos_do_pedido(pedido)
    area = solicitante["area"] if solicitante else None
    nome = solicitante["nome"] if solicitante else ""
    motivo = motivo or motivo_publico(campos, area, ferr)
    # o aviso de atraso só faz sentido quando o motivo pode ser "ainda não chegou"; com folha de
    # outra área, fornecedor fora do cadastro ou limite de voltas, ele só confundiria
    aviso = (
        aviso_do_pedido(campos, ferr.info_base, _data_do_pedido(pedido))
        if motivo in (None, "referencia_relativa")
        else None
    )
    texto = rascunho_escalar(nome, motivo, aviso)
    data_base = ferr.info_base.get("pagamentos_ate")
    if validar_sem_detalhes(texto, date.fromisoformat(data_base).strftime("%d/%m/%Y") if data_base else None):
        texto = rascunho_escalar("", None, None)  # defesa: o mínimo, sem nada do pedido
    return texto


def decidir_por_regras(pedido: dict, ferr: Ferramentas) -> dict:
    ferr.conferir_versao()  # base nova publicada? troca sem reiniciar
    solicitante = ferr.consultar_solicitante(pedido["id_pedido"])
    if solicitante is None:
        return _escalar(pedido, None, "Solicitante fora do cadastro.", ferr)
    area = solicitante["area"]

    if pedido["folha"]:
        if area not in AREAS_FOLHA:
            motivo = f"Folha: solicitante é de {area}, não de RH ou Finanças."
            return _escalar(pedido, solicitante, motivo, ferr)
        candidatos = ferr.buscar_pagamentos(
            folha=True,
            mes=pedido["mes"],
            valor_exato=pedido["valor_exato"],
            )
        return _decidir_candidatos(pedido, solicitante, candidatos, ferr)

    if pedido["referencia_relativa"]:
        return _escalar(
            pedido,
            solicitante,
            f"Pedido cita pagamento que saiu '{pedido['referencia_relativa']}'; "
            "não há pagamento nessa data. Sem comprovante correspondente.",
            ferr,
        )

    if pedido.get("varios_comprovantes"):
        return _pedir(pedido, solicitante, "Pedido de vários comprovantes de uma vez; perguntar qual.", ferr)

    if pedido.get("protocolo"):
        candidatos = ferr.buscar_pagamentos(protocolo=pedido["protocolo"])
        return _decidir_candidatos(pedido, solicitante, candidatos, ferr)

    ident = identificar_do_pedido(pedido, ferr)
    if ident["confianca"] == "ambigua":
        nomes = ", ".join(c["nome"] for c in ident["candidatos"])
        return _pedir(pedido, solicitante, f"Fornecedor ambíguo ({nomes}); perguntar qual.", ferr, ident)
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
            ferr,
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
    return _decidir_candidatos(pedido, solicitante, candidatos, ferr, ident)


def _decidir_candidatos(pedido, solicitante, candidatos, ferr, ident=None) -> dict:
    area = solicitante["area"]
    if not candidatos:
        return _escalar(
            pedido,
            solicitante,
            "Nenhum comprovante correspondente nos arquivos.",
            ferr,
            identificacao=ident,
        )


    if len(candidatos) == 1:
        pag = candidatos[0]
        if not pag["confiavel"]:
            return _escalar(
                pedido,
                solicitante,
                f"Pagamento {pag['protocolo'] or 'sem protocolo'} encontrado, mas "
                f"marcado como não confiável ({', '.join(pag['marcas'])}).",
                ferr,
                pagamento=pag,
                identificacao=ident,
            )
        perm = ferr.checar_permissao(area, pag)
        if not perm["permitido"]:
            return _escalar(
                pedido,
                solicitante,
                f"Solicitante da área {area}; {perm['motivo']}.",
                ferr,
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
        return trava_final(decisao, ferr, pedido)

    permitidos = [c for c in candidatos if ferr.checar_permissao(area, c)["permitido"]]
    if not permitidos:
        return _escalar(
            pedido,
            solicitante,
            f"{len(candidatos)} pagamentos possíveis, nenhum de centro de custo da área {area}.",
            ferr,
            identificacao=ident,
        )
    return _pedir(
        pedido,
        solicitante,
        f"{len(candidatos)} pagamentos diferentes possíveis; perguntar {o_que_falta(pedido, ferr)}.",
        ferr,
        ident,
    )


def _pedir(pedido, solicitante, justificativa, ferr, ident=None) -> dict:
    texto = texto_de_pedir(pedido, solicitante["nome"], ferr)
    return _decisao(pedido, PEDIR, solicitante, justificativa, None, texto, ident)


# ------------------------------------------------------------ texto ao solicitante quando pede


_SUFIXOS_DITOS = {"ME": r"\bME\b", "LTDA": r"\bLTDA\b", "S.A.": r"\bS\.?\s?A\b\.?", "EPP": r"\bEPP\b"}


def identificar_do_pedido(pedido: dict, ferr: Ferramentas, so_cadastro: bool = False) -> dict:
    """identificar_fornecedor com o nome citado; se der ambíguo ("Praça Logística": ME, Ltda ou
    S.A.), procura a escolha nas respostas da pessoa ("a ME", "Praça Logística S.A."). Se uma
    resposta aponta um só dos candidatos, ele vira o fornecedor com confiança alta."""
    campos = campos_do_pedido(pedido)
    ident = ferr.identificar_fornecedor(campos.get("fornecedor_citado"), so_cadastro=so_cadastro)
    respostas = [chave_nome(t) for t in (pedido.get("partes") or [])[1:]]
    if ident["confianca"] != "ambigua" or not respostas:
        return ident
    escolhidos = []
    for cand in ident["candidatos"]:
        chave = chave_nome(cand["nome"])
        sufixo = next((s for s in _SUFIXOS_DITOS if chave.endswith(" " + s)), None)
        padrao = _SUFIXOS_DITOS.get(sufixo)
        if any(chave in r or (padrao and re.search(padrao, r)) for r in respostas):
            escolhidos.append(cand)
    if len(escolhidos) == 1:
        return {"confianca": "alta", "metodo": "fornecedor escolhido pela pessoa na conversa",
                "candidatos": escolhidos}
    return ident


def o_que_falta(pedido: dict, ferr: Ferramentas | None = None) -> str:
    """O que pedir à pessoa, decidido SÓ pelos campos do pedido e pelo cadastro de fornecedores
    (nunca pelo que a busca achou)."""
    campos = campos_do_pedido(pedido)
    tem_data_ou_valor = campos["data"] is not None or campos["valor_exato"] is not None
    # sem fornecedor: só quando o texto não tem nome nenhum sem ler (senão as regras é que não
    # entenderam o nome, e perguntar o fornecedor a quem já disse seria errado)
    sem_nome = "nome_nao_interpretado" not in (campos.get("motivos_nao_lido") or [])
    if not (campos.get("fornecedor_citado") or campos.get("protocolo") or campos.get("folha")) and sem_nome:
        return "o fornecedor" if tem_data_ou_valor else "o fornecedor e a data ou o valor do pagamento"
    if ferr is not None and campos.get("fornecedor_citado") and not campos.get("protocolo"):
        # só o cadastro: a pergunta não pode depender de nomes que só aparecem nos pagamentos
        ident = identificar_do_pedido(pedido, ferr, so_cadastro=True)
        if ident["confianca"] == "ambigua":
            nomes = [c["nome"] for c in ident["candidatos"]]
            if len(nomes) > MAX_NOMES_NA_PERGUNTA:
                return "o nome completo do fornecedor, com ME, Ltda, S.A. ou EPP"
            return "qual fornecedor: " + ", ".join(nomes[:-1]) + " ou " + nomes[-1]
    if campos["data"] is None and campos["valor_exato"] is None:
        return "a data ou o valor exato do pagamento"
    if campos["data"] is None:
        return "a data do pagamento"
    return "o valor exato do pagamento"


def texto_de_pedir(pedido: dict, nome: str, ferr: Ferramentas | None = None) -> str:
    """Texto de pedir_informacao (regras e agente): um por pedido, ou o dado que falta."""
    if campos_do_pedido(pedido).get("varios_comprovantes"):
        return rascunho_um_por_pedido(nome)
    return rascunho_pedir_informacao(nome, o_que_falta(pedido, ferr))


# ------------------------------------------------------------ trava final


def trava_final(decisao: dict, ferr: Ferramentas, pedido: dict | None = None) -> dict:
    """Última barreira, em código, antes de qualquer `enviar` (vale para regras e para a IA).

    Bloqueia (vira escalar) se: não há pagamento/protocolo/arquivo; o pagamento não é confiável;
    a permissão, rechecada aqui do zero com a área do cadastro, falha; a resposta viola a política;
    ou (agente) a escolha entre vários pagamentos não se sustenta (problemas_da_escolha).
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
    if pag and decisao.get("escolha"):
        problemas += problemas_da_escolha(decisao["escolha"], pag)
    if problemas:
        pedido = pedido or ferr.pedidos.get(decisao["id_pedido"]) or {"id_pedido": decisao["id_pedido"]}
        bloqueada = _escalar(
            pedido,
            solicitante,
            f"Trava final bloqueou o envio: {'; '.join(problemas)}.",
            ferr,
        )
        bloqueada["trava_acionada"] = True
        return bloqueada
    return decisao


def problemas_da_escolha(escolha: dict, pag: dict) -> list[str]:
    """Confere, em código, a escolha do agente entre os pagamentos da busca de onde ele veio.

    `escolha` = a busca decisiva (a última em que o escolhido apareceu): `achados` (a lista
    inteira, não só o que o modelo viu), `ordenar_por`, `sentido` e o `criterio` que o modelo
    registrou. Se a busca devolveu um só pagamento, não há escolha a conferir. Com vários:
    - o critério precisa estar registrado e a busca precisa estar ordenada (é a ordenação que
      torna o critério verificável: "o mais recente" = o primeiro por data decrescente);
    - nenhum registro não confiável pode vir antes do escolhido nessa ordem nem empatar com ele
      (o extremo do critério seria duvidoso);
    - nenhum outro pagamento pode empatar com o escolhido (o critério não deixaria um só).
    Registros sem o campo da ordenação (data ou valor vazios) não têm posição e não contam.
    """
    achados = escolha.get("achados") or []
    if len(achados) <= 1:
        return []
    n = len(achados)
    if not (escolha.get("criterio") or "").strip():
        return [f"escolheu um entre {n} pagamentos sem registrar o critério"]
    campo = escolha.get("ordenar_por")
    if campo not in ("data", "valor"):
        return [f"escolheu um entre {n} pagamentos de uma busca sem ordenação"]
    chave = pag.get(campo)
    if chave is None:
        return [f"o pagamento escolhido não tem {campo}: o critério não se aplica"]
    decrescente = escolha.get("sentido") == "decrescente"
    antes_ou_empate = [
        p
        for p in achados
        if not _mesmo_registro(p, pag)
        and p.get(campo) is not None
        and (p[campo] >= chave if decrescente else p[campo] <= chave)
    ]
    problemas = []
    if any(not p.get("confiavel") for p in antes_ou_empate):
        problemas.append("registro não confiável no extremo do critério ou empatado com o escolhido")
    if any(p[campo] == chave and p.get("confiavel") for p in antes_ou_empate):
        problemas.append("outro pagamento empatado com o escolhido no critério")
    return problemas


def _mesmo_registro(p: dict, q: dict) -> bool:
    return all(p.get(k) == q.get(k) for k in ("protocolo", "arquivo", "linha"))


# ------------------------------------------------------------ montagem


def _escalar(pedido, solicitante, justificativa, ferr, pagamento=None, identificacao=None) -> dict:
    texto = resposta_de_escalar(pedido, solicitante, ferr)
    if aviso_do_pedido(campos_do_pedido(pedido), ferr.info_base, _data_do_pedido(pedido)):
        justificativa += " A data pedida é próxima ou posterior à data mais recente da base."
    return _decisao(
        pedido,
        ESCALAR,
        solicitante,
        justificativa,
        pagamento,
        texto,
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
