"""Rascunho de resposta ao solicitante e validador da política.

Política: até 5 linhas, cordial, em português.
- enviar: cita fornecedor, data e valor; conta só com os 4 últimos dígitos; nunca o código de barras.
- pedir_informacao: diz exatamente o que falta.
- escalar: avisa que o financeiro vai retornar.
"""

import re

from .normalizacao import ultimos_digitos_conta

MAX_LINHAS = 5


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
    linhas = [
        f"Olá, {primeiro_nome(solicitante)}! Segue o comprovante do pagamento a {fornecedor}.",
        f"Data: {data} · Valor: {formatar_valor(pagamento['valor'])} · Protocolo: {pagamento['protocolo']}.",
        destino,
        "Qualquer dúvida, estamos à disposição.",
    ]
    return "\n".join(linha for linha in linhas if linha)


def rascunho_pedir_informacao(solicitante: str, fornecedor: str, quantidade: int, falta: str) -> str:
    return "\n".join(
        [
            f"Olá, {primeiro_nome(solicitante)}! Encontramos {quantidade} pagamentos para {fornecedor}.",
            f"Para enviar o comprovante certo, pode nos informar {falta}?",
            "Assim que recebermos, enviamos o comprovante.",
        ]
    )


def rascunho_escalar(solicitante: str, aviso: str | None = None) -> str:
    """`aviso`: por exemplo, que o pagamento pode ainda não ter chegado à base (ver politica.py)."""
    linhas = [
        f"Olá, {primeiro_nome(solicitante)}! Recebemos seu pedido de comprovante.",
        aviso,
        "Ele foi encaminhado ao time financeiro, que vai retornar em breve.",
    ]
    return "\n".join(linha for linha in linhas if linha)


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
