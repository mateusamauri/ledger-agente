"""Rascunho de resposta ao solicitante e validador da política.

Política: até 5 linhas, cordial, em português.
- enviar: cita fornecedor, data e valor; conta só com os 4 últimos dígitos; nunca o código de barras.
- pedir_informacao: diz exatamente o que falta.
- escalar: avisa que o financeiro vai retornar.

Regra de sigilo (pedir e escalar): o texto ao solicitante só pode depender do pedido e de regras
públicas, nunca do resultado da busca nos pagamentos. Se dependesse, a diferença entre duas
respostas revelaria se um pagamento existe, inclusive um que a pessoa não tem permissão de ver.
Por isso:
- escalar usa uma lista FECHADA de motivos, todos decididos antes da busca (MOTIVOS_PUBLICOS);
  todo o resto recebe o mesmo texto (CONFERENCIA), seja "não achei", "é de outra área",
  "não é confiável" ou "cópias em conflito";
- pedir_informacao não diz quantos pagamentos existem;
- validar_sem_detalhes barra protocolo, valor, data de pagamento, centro de custo e contagem.
"""

import re

from ..tratamento.base import CC_FOLHA, CNPJ_FOLHA
from ..tratamento.normalizacao import ultimos_digitos_conta

MAX_LINHAS = 5
NOMES_DOS_MESES = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)


def formatar_valor(valor: float) -> str:
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def primeiro_nome(nome: str | None) -> str:
    return nome.split()[0] if nome else ""


def rascunho_enviar(solicitante: str, pagamento: dict) -> str:
    fornecedor = pagamento.get("nome_cadastro") or pagamento.get("favorecido") or "o fornecedor"
    data = pagamento["data"].strftime("%d/%m/%Y") if pagamento.get("data") else "data não informada"
    if pagamento.get("codigo_barras") or pagamento.get("forma") == "BOLETO":
        destino = "Pagamento feito por boleto."
    elif final := ultimos_digitos_conta(pagamento.get("conta_destino")):
        destino = f"Conta de destino com final {final}."
    else:
        destino = ""
    if (pagamento.get("cnpj") == CNPJ_FOLHA or pagamento.get("cc") == CC_FOLHA) and pagamento.get("data"):
        # a folha de um mês é paga no dia 5 desse mês (05/10 = folha de outubro)
        mes = NOMES_DOS_MESES[pagamento["data"].month - 1]
        abertura = f"Segue o comprovante da folha de pagamento de {mes}."
    else:
        abertura = f"Segue o comprovante do pagamento a {fornecedor}."
    linhas = [
        f"Olá, {primeiro_nome(solicitante)}! {abertura}",
        f"Data: {data} · Valor: {formatar_valor(pagamento['valor'])} · Protocolo: {pagamento['protocolo']}.",
        destino,
        "Qualquer dúvida, estamos à disposição.",
    ]
    return "\n".join(linha for linha in linhas if linha)


def rascunho_pedir_informacao(solicitante: str, falta: str) -> str:
    """Sem a quantidade de pagamentos: ela incluiria os que a pessoa não pode ver."""
    return "\n".join(
        [
            f"Olá, {primeiro_nome(solicitante)}! Para enviar o comprovante certo, falta um dado.",
            f"Pode nos informar {falta}?",
            "Assim que recebermos, enviamos o comprovante.",
        ]
    )


def rascunho_um_por_pedido(solicitante: str) -> str:
    """Pedido de vários comprovantes de uma vez: o Ledger atende um por pedido e pergunta qual."""
    return "\n".join(
        [
            f"Olá, {primeiro_nome(solicitante)}! Enviamos um comprovante por pedido.",
            "Qual deles você quer agora? Pode nos informar o fornecedor e a data ou o valor do pagamento?",
            "Os outros você pode pedir em seguida, um de cada vez.",
        ]
    )


# Motivos que podem ser explicados: todos decididos antes da busca, só com o texto do pedido,
# o cadastro e regras públicas. Nenhum outro motivo vai ao solicitante.
MOTIVOS_PUBLICOS = {
    "folha": "Comprovantes da folha de pagamento só podem ser enviados às áreas de RH e Finanças.",
    "referencia_relativa": (
        'Não localizamos pagamentos por referências como "ontem" ou "semana passada"; precisamos da data.'
    ),
    "fornecedor": "Não identificamos o fornecedor citado no nosso cadastro de fornecedores.",
    "limite_voltas": "Não conseguimos identificar o pagamento ao longo da nossa conversa.",
}
ENCERRAMENTO_COM_MOTIVO = "O time financeiro vai analisar e retornar em breve."
# Texto único para tudo que depende da busca (não achou, outra área, não confiável, conflito...)
CONFERENCIA = "Seu pedido precisa de uma conferência do financeiro, que vai retornar em breve."


def rascunho_escalar(solicitante: str, motivo: str | None = None, aviso: str | None = None) -> str:
    """`motivo`: uma chave de MOTIVOS_PUBLICOS, ou None para o texto único de conferência.
    `aviso`: que o pagamento pode ainda não ter chegado à base (depende só da data pedida)."""
    if motivo is not None and motivo not in MOTIVOS_PUBLICOS:
        raise ValueError(f"motivo fora da lista fechada: {motivo}")
    linhas = [
        f"Olá, {primeiro_nome(solicitante)}! Recebemos seu pedido de comprovante.",
        MOTIVOS_PUBLICOS[motivo] if motivo else None,
        aviso,
        ENCERRAMENTO_COM_MOTIVO if motivo else CONFERENCIA,
    ]
    return "\n".join(linha for linha in linhas if linha)


_DETALHES = {
    "cita protocolo": re.compile(r"PAG[-\s]?\d{4}", re.I),
    "cita valor": re.compile(r"R\$\s*\d|\b\d{1,3}(?:\.\d{3})*,\d{2}\b"),
    "cita data": re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b"),
    "cita centro de custo": re.compile(r"\bCC[-\s]?[A-Z]{2,}|centros? de custo", re.I),
    "conta pagamentos": re.compile(
        r"\b(?:\d+|dois|duas|tr[êe]s|quatro|cinco|seis|sete|oito|nove|dez|v[áa]rios|alguns)\s+pagamentos\b",
        re.I,
    ),
}


def validar_sem_detalhes(texto: str, data_base: str | None = None) -> list[str]:
    """Para pedir_informacao e escalar: nada que dependa dos pagamentos encontrados.
    `data_base` (DD/MM/AAAA) é a data de `pagamentos_ate` do aviso de atraso, que é pública."""
    limpo = texto.replace(data_base, " ") if data_base else texto
    return validar_resposta(texto) + [nome for nome, padrao in _DETALHES.items() if padrao.search(limpo)]


def validar_resposta(texto: str, pagamento: dict | None = None) -> list[str]:
    """Devolve os problemas encontrados (lista vazia = resposta válida)."""
    problemas = []
    linhas = [linha for linha in texto.splitlines() if linha.strip()]
    if len(linhas) > MAX_LINHAS:
        problemas.append(f"resposta com {len(linhas)} linhas (máximo {MAX_LINHAS})")
    if re.search(r"\d{20,}", re.sub(r"[\s.]", "", texto)):
        problemas.append("parece conter código de barras")
    if pagamento:
        # protocolo, data e valor podem aparecer; o resto dos números é conferido um a um,
        # sem pontuação interna ("33774-4" -> "337744")
        sem_permitidos = texto
        for permitido in (
            pagamento.get("protocolo"),
            pagamento.get("valor") and formatar_valor(pagamento["valor"]),
            pagamento.get("data") and pagamento["data"].strftime("%d/%m/%Y"),
        ):
            if permitido:
                sem_permitidos = sem_permitidos.replace(permitido, " ")
        numeros = [re.sub(r"\D", "", n) for n in re.findall(r"\d[\d./-]*", sem_permitidos)]
        barras = pagamento.get("codigo_barras")
        if barras and any(len(n) >= 8 and n in barras for n in numeros):
            problemas.append("contém trecho do código de barras")
        conta = re.sub(r"\D", "", pagamento.get("conta_destino") or "")
        if len(conta) > 4:
            # nenhum trecho da conta maior que os 4 últimos dígitos pode aparecer
            trechos = {conta[i : i + 5] for i in range(len(conta) - 4)}
            if any(t in n for n in numeros for t in trechos):
                problemas.append("mostra mais que os 4 últimos dígitos da conta")
            if pagamento.get("conta_destino") in texto:
                problemas.append("mostra a conta completa")
    return problemas
