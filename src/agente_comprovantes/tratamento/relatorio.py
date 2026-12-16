"""Relatório de qualidade da base, em duas partes.

1. Invariantes — regras que valem para qualquer base e BLOQUEIAM a publicação se falharem.
2. Retrato — as contagens desta base (o que foi lido, marcado, corrigido, deduplicado).
   Não há metas fixas aqui: o retrato da base do case é conferido por um teste
   (tests/test_integracao.py), não pelo script.
"""

import json
import re
from collections import Counter

from .base import CC_FOLHA, CNPJ_FOLHA, MARCAS_IMPEDITIVAS, ResultadoBase, _onde

DESCRICAO_MARCAS = {
    "sem_protocolo": "registro sem protocolo",
    "protocolo_invalido": "protocolo fora do padrão PAG-AAAA-NNNNNN",
    "data_ausente": "data vazia",
    "data_invalida": "data impossível (mês 13, 31/04, mês 'xxx') ou fora de 2026",
    "valor_ausente": "valor vazio",
    "valor_invalido": "valor ilegível",
    "valor_zero": "valor igual a zero",
    "valor_negativo": "valor negativo",
    "valor_suspeito_x100": "acima de R$ 1 milhão fora a folha (vírgula decimal perdida?)",
    "cnpj_ausente": "CNPJ vazio e sem como recuperar pelo nome",
    "cnpj_invalido": "CNPJ malformado e sem como corrigir com evidência",
    "fornecedor_fora_cadastro": "CNPJ válido que não está na aba fornecedores",
    "cc_ausente": "centro de custo vazio (a política manda usar o CC padrão do fornecedor)",
    "cc_invalido": "centro de custo que não existe no cadastro (ex.: CC-FIN-97)",
    "forma_ausente": "forma de pagamento vazia",
    "forma_invalida": "forma de pagamento não reconhecida",
    "via_ausente": "via não informada (assumida 1ª via)",
    "linha_truncada": "linha de largura fixa cortada antes dos 103 caracteres",
    "linha_reparada": "linha TXT com separador faltando ou duplicado, reparada",
    "linha_malformada": "linha TXT que não foi possível reparar",
    "xml_reparado": "bloco XML reparado (& sem escape ou tag sem fechamento)",
    "registro_ilegivel": "bloco XML que não foi possível ler",
    "conflito_entre_copias": "cópias da mesma via do protocolo discordam em data, valor, CNPJ ou CC",
}

DESCRICAO_CORRECOES = {
    "cnpj_letra_o": "CNPJ com letra O no lugar de 0; trocado só porque o resultado existe no cadastro",
    "cnpj_pelo_nome_cnpj_invalido": "CNPJ malformado corrigido: nome bate exatamente com um "
    "único fornecedor do cadastro",
    "cnpj_pelo_nome_cnpj_ausente": "CNPJ vazio preenchido: nome bate exatamente com um único "
    "fornecedor do cadastro",
    "cc_formato": "CC fora do padrão (CCMKT01, MKT-03, minúsculas) padronizado; só se o "
    "resultado existe no cadastro",
    "nome_mojibake": "nome com mojibake (UTF-8 lido como cp1252) corrigido",
    "valor_x100_por_copia": "valor x100 corrigido porque outra cópia do protocolo traz o valor /100",
}


# ---------------------------------------------------------------- números do retrato


def apurar(r: ResultadoBase) -> dict:
    """Contagens da base. O teste de integração confere as da base do case."""
    leitura = r.ocorrencias_leitura
    txt = leitura.get("txt", Counter())
    xml = leitura.get("xml", Counter())
    protocolos = Counter(x["protocolo"] for x in r.registros if x["protocolo"])
    brutos = [json.loads(x["campos_brutos"]) for x in r.registros]
    return {
        "registros_lidos": len(r.registros),
        "pagamentos": len(r.pagamentos),
        "confiaveis": sum(x["confiavel"] for x in r.pagamentos),
        "rodapes": len(r.rodapes),
        "rodapes_batendo": sum(x["bate"] for x in r.rodapes),
        "pares_de_vias": r.duplicatas["par_de_vias"],
        "copias_outro_arquivo": r.duplicatas["copia_outro_arquivo"],
        "copias_mesmo_arquivo": r.duplicatas["copia_mesmo_arquivo"],
        "protocolos_duplicados": sum(1 for n in protocolos.values() if n > 1),
        "protocolos_unicos": len(protocolos),
        "sem_protocolo": sum(1 for x in r.registros if not x["protocolo"]),
        "pagamentos_fora_cadastro": sum(1 for x in r.registros if "fornecedor_fora_cadastro" in x["marcas"]),
        "registros_folha": sum(1 for x in r.pagamentos if x["cnpj"] == CNPJ_FOLHA or x["cc"] == CC_FOLHA),
        "grafias_forma": len({b["forma"] for b in brutos if b["forma"]}),
        "valor_suspeito_x100": sum(1 for x in r.registros if "valor_suspeito_x100" in x["marcas"]),
        "cc_vazio": sum(1 for b in brutos if not b["centro_custo"]),
        "conflitos_entre_copias": sum(1 for x in r.pagamentos if "conflito_entre_copias" in x["marcas"]),
        "linhas_vazias_txt": txt["linha_vazia"],
        "linhas_txt_separador_faltando": txt["reparo_separador_faltando"],
        "linhas_txt_separador_duplicado": txt["reparo_separador_duplicado"],
        "linhas_fixas_truncadas": txt["linha_fixa_truncada"],
        "xml_amp_sem_escape": xml["reparo_amp_sem_escape"],
        "xml_tags_sem_fechamento": sum(
            v for k, v in xml.items() if k.startswith("reparo_tag_sem_fechamento")
        ),
        "xml_registros_perdidos": xml["bloco_incompleto_descartado"],
    }


# ---------------------------------------------------------------- texto


def gerar(
    r: ResultadoBase,
    manifesto: list[dict],
    invariantes: list[dict],
    removidos: list[dict],
    versao: dict,
    segundos: float,
) -> str:
    n = apurar(r)
    situacoes = Counter(m["situacao"] for m in manifesto)
    marcas_reg = Counter(m for x in r.registros for m in x["marcas"])
    marcas_pag = Counter(m for x in r.pagamentos for m in x["marcas"])
    formatos = Counter(x["formato"] for x in r.registros)
    sai = []
    w = sai.append

    w("# Qualidade dos dados — comprovantes\n")
    w(
        f"> Gerado por `scripts/atualizar_base.py` em {versao['atualizada_em'].replace('T', ' ')} "
        f"({segundos:.0f}s). Versão da base **{versao['versao_base']}**; pagamentos até "
        f"{versao['pagamentos_ate'] or '—'}. Não editar à mão: rode o script de novo.\n"
    )
    w("**Resumo:**")
    for linha in resumo(n, situacoes, invariantes):
        w(f"- {linha}")
    w("")

    w("## Parte 1 — Invariantes (portão de publicação)\n")
    w("Valem para qualquer base. Se uma falhar, a base nova **não** substitui a anterior.\n")
    w("| Invariante | Situação | Detalhe |")
    w("|---|:---:|---|")
    for i in invariantes:
        w(f"| {i['nome']} | {'ok' if i['ok'] else '**FALHOU**'} | {i['detalhe']} |")
    w("")
    divergentes = [x for x in r.rodapes if not x["bate"]]
    w(f"Rodapés divergentes: {len(divergentes)}" + (" (ver tabela de rodapés)." if divergentes else "."))
    w("")

    w("## Arquivos de entrada\n")
    w(
        f"{len(manifesto)} arquivos: "
        + ", ".join(f"{_n(q)} {s}" for s, q in sorted(situacoes.items()))
        + ".\n"
    )
    w(
        "- **ok**: lido por inteiro; **parcial**: lido, mas parte do conteúdo se perdeu (ex.: arquivo "
        "cortado no meio); **quarentena**: não entra na base; **duplicado**: mesmo conteúdo de outro "
        "arquivo, entra uma vez só.\n"
    )
    fora_do_ok = [m for m in manifesto if m["situacao"] != "ok"]
    if fora_do_ok:
        w("| Arquivo | Situação | Motivo |")
        w("|---|---|---|")
        for m in fora_do_ok:
            w(f"| {m['caminho']} | {m['situacao']} | {m['motivo'] or ''} |")
        w("")
    if removidos:
        w("**Arquivos que saíram da pasta de entrada** (seus registros saíram da base):\n")
        for m in removidos:
            w(f"- {m['caminho']} ({_n(m['registros'])} registros, lido em {m['lido_em']})")
        w("")

    w("## Parte 2 — Retrato desta base\n")
    w("| Contagem | Valor |")
    w("|---|---:|")
    for chave, valor in n.items():
        w(f"| {chave.replace('_', ' ')} | {_n(valor)} |")
    w("")
    sem_hifen = sum(
        1
        for x in r.registros
        if re.fullmatch(r"CC[A-Z]{2,3}\d{2}", str(json.loads(x["campos_brutos"])["centro_custo"]))
    )
    w(
        f"CC vazio conta só o centro de custo realmente vazio; outros {_n(sem_hifen)} vêm sem hífen "
        "(`CCMKT01`) e são padronizados porque o código existe no cadastro.\n"
    )

    w("### Defeitos, tratamento e destino\n")
    w(
        "Um defeito **sinalizado** fica numa marca do registro; se a marca for impeditiva, o "
        "pagamento é não confiável e nunca é enviado. Um defeito **descartado** não vira registro "
        "(ou o registro se perde). **Corrigido** só com evidência, e a correção fica no registro.\n"
    )
    w("| Defeito | Ocorrências | Tratamento | Destino |")
    w("|---|---:|---|---|")
    for linha in tabela_de_defeitos(r, marcas_reg):
        w("| " + " | ".join(linha) + " |")
    w("")

    w("### Leitura por formato\n")
    w("| Formato | Registros |")
    w("|---|---:|")
    for formato, qtd in sorted(formatos.items()):
        w(f"| {formato} | {_n(qtd)} |")
    w(f"| **total** | **{_n(sum(formatos.values()))}** |\n")
    for formato, ocorrencias in sorted(r.ocorrencias_leitura.items()):
        w(f"**{formato.upper()}** — ocorrências de leitura:\n")
        for chave, qtd in sorted(ocorrencias.items()):
            w(f"- `{chave}`: {_n(qtd)}")
        w("")

    w("### Marcas de qualidade\n")
    w(
        "Um registro pode ter várias marcas. As marcas em **negrito** tornam o pagamento "
        "não confiável (`confiavel = False`): ele nunca pode ser enviado.\n"
    )
    w("| Marca | Registros lidos | Pagamentos (após dedupe) | Significado |")
    w("|---|---:|---:|---|")
    for marca in sorted(set(marcas_reg) | set(marcas_pag), key=lambda m: -marcas_reg[m]):
        nome = f"**{marca}**" if marca in MARCAS_IMPEDITIVAS else marca
        descricao = DESCRICAO_MARCAS.get(marca, "")
        w(f"| {nome} | {_n(marcas_reg[marca])} | {_n(marcas_pag[marca])} | {descricao} |")
    w("")

    w("### Correções feitas (só com evidência)\n")
    w(
        "Cada correção fica registrada na coluna `correcoes` do próprio registro, com o valor "
        "original e o motivo. O valor bruto continua em `campos_brutos`.\n"
    )
    w("| Correção | Quantidade | Evidência |")
    w("|---|---:|---|")
    for chave, qtd in sorted(r.correcoes.items(), key=lambda kv: -kv[1]):
        descricao = DESCRICAO_CORRECOES.get(chave)
        if descricao is None and chave.endswith("_preenchido_por_copia"):
            descricao = "campo vazio na cópia principal, preenchido com o de outra cópia do protocolo"
        w(f"| {chave} | {_n(qtd)} | {descricao or ''} |")
    w("")
    w(
        "Não corrigido de propósito: datas impossíveis, valores negativos/zero, CC inexistente e "
        "valores x100 sem outra cópia que confirme. Ficam marcados.\n"
    )

    w("### Duplicatas por protocolo\n")
    w("| Tipo | Protocolos | Quem prevalece |")
    w("|---|---:|---|")
    pares = _n(r.duplicatas["par_de_vias"])
    w(f"| par de vias (1ª + 2ª) | {pares} | a 2ª via, e o `arquivo` apontado é o dela |")
    w(
        f"| cópia em outro arquivo | {_n(r.duplicatas['copia_outro_arquivo'])} | a com menos "
        "marcas impeditivas; empate pela ordem de arquivo/linha |"
    )
    w(f"| cópia no mesmo arquivo | {_n(r.duplicatas['copia_mesmo_arquivo'])} | idem |")
    w("")
    w(
        "Cópias da mesma via que discordam em data, valor, CNPJ ou CC: o pagamento recebe "
        "`conflito_entre_copias`, fica não confiável e a política escala. 1ª e 2ª via diferentes não "
        "é conflito: vale a 2ª via, e a diferença fica anotada em `observacoes`.\n"
    )
    conflitos = [x for x in r.pagamentos if "conflito_entre_copias" in x["marcas"]]
    w(f"**Conflitos entre cópias: {len(conflitos)}.**\n")
    for x in conflitos:
        w(
            f"- {x['protocolo']} — origens: {_onde(x)}, {', '.join(x['copias'])}. "
            + "; ".join(o for o in x["observacoes"] if "diverge entre" in o)
        )
    if conflitos:
        w("")

    w("### Rodapés TOTAL\n")
    w(
        "TXT trazem quantidade e soma (o layout fixo, só a quantidade); Excel traz só a soma, por aba. "
        "XML não tem rodapé.\n"
    )
    w("| Arquivo | Aba | Qtd. declarada | Qtd. lida | Soma declarada | Soma lida | Diferença | Bate |")
    w("|---|---|---:|---:|---:|---:|---:|:---:|")
    for x in sorted(r.rodapes, key=lambda x: (x["bate"], x["arquivo"], x["aba"] or "")):
        w(
            f"| {x['arquivo']} | {x['aba'] or ''} | {_num(x['qtd_declarada'], 0)} | "
            f"{x['qtd_lida']} | {_num(x['soma_declarada'])} | {_num(x['soma_lida'])} | "
            f"{_num(x['diferenca_soma'])} | {'sim' if x['bate'] else '**não**'} |"
        )
    w("")
    return "\n".join(sai)


def resumo(n: dict, situacoes: Counter, invariantes: list[dict]) -> list[str]:
    """As 4 linhas do topo do relatório, calculadas da base (valem para qualquer base)."""
    arquivos = sum(situacoes.values())
    partes = [f"{_n(situacoes.get('ok', 0))} inteiros"]
    rotulos = {"parcial": "parciais", "quarentena": "em quarentena", "duplicado": "duplicados"}
    for situacao, rotulo in rotulos.items():
        if situacoes.get(situacao):
            partes.append(f"{_n(situacoes[situacao])} {rotulo}")
    divergentes = n["rodapes"] - n["rodapes_batendo"]
    rodapes = (
        f"os {_n(n['rodapes'])} rodapés batem em contagem e soma"
        if not divergentes
        else f"{_n(divergentes)} de {_n(n['rodapes'])} rodapés divergem"
    )
    falhas = sum(not i["ok"] for i in invariantes)
    portao = (
        f"os {len(invariantes)} invariantes passam"
        if not falhas
        else f"{falhas} de {len(invariantes)} invariantes falham"
    )
    return [
        f"{_n(arquivos)} arquivos lidos ({', '.join(partes)}) dão {_n(n['registros_lidos'])} registros; "
        f"{rodapes}, e {portao}.",
        f"{_n(n['protocolos_duplicados'])} protocolos repetidos foram resolvidos ({_n(n['pares_de_vias'])} "
        f"pares de 1ª e 2ª via, valendo a 2ª), deixando {_n(n['pagamentos'])} pagamentos, "
        f"{_n(n['protocolos_unicos'])} com protocolo único.",
        f"{_n(n['confiaveis'])} pagamentos são confiáveis. Os demais levam marca impeditiva (sem protocolo, "
        "linha truncada, CC inexistente, valor ou data impossíveis…) e nunca são enviados.",
        "Defeitos de formato (encoding, `&` sem escape, separadores, cabeçalhos variáveis) são reparados e "
        "sinalizados; nada é corrigido sem evidência. A tabela \"Defeitos, tratamento e destino\" detalha "
        "cada caso.",
    ]


def tabela_de_defeitos(r: ResultadoBase, marcas_reg: Counter) -> list[tuple[str, str, str, str]]:
    """Uma linha por defeito: (defeito, ocorrências, tratamento, destino), com as contagens desta base."""
    leitura = r.ocorrencias_leitura
    xml, txt, excel = (leitura.get(f, Counter()) for f in ("xml", "txt", "excel"))
    cor = Counter(r.correcoes)

    def marca(nome: str) -> str:
        if nome in MARCAS_IMPEDITIVAS:
            return f"sinalizado (`{nome}`); não confiável, nunca é enviado"
        return f"sinalizado (`{nome}`); pode ser enviado"

    tags = sum(v for k, v in xml.items() if k.startswith("reparo_tag_sem_fechamento"))
    linhas = [
        ("XML declara ISO-8859-1, mas é UTF-8", f"{_n(xml['encoding_declarado_divergente'])} arquivos",
         "decodificado pelos bytes, não pela declaração", "corrigido, sem perda"),
        ("XML com `&` sem escape", f"{_n(xml['reparo_amp_sem_escape'])} blocos",
         "reparo bloco a bloco", marca("xml_reparado")),
        ("XML com tag sem fechamento", f"{_n(tags)} blocos", "reparo bloco a bloco", marca("xml_reparado")),
        ("XML cortado no meio do último registro", f"{_n(xml['bloco_incompleto_descartado'])} registros",
         "bloco incompleto não é lido; arquivo fica como *parcial*", "descartado"),
        ("TXT em cp1252", f"{_n(txt['encoding_cp1252'])} arquivos", "detecção da codificação",
         "corrigido, sem perda"),
        ("TXT com linha vazia", f"{_n(txt['linha_vazia'])} linhas", "ignorada", "descartado (não é dado)"),
        ("TXT com cabeçalho repetido no meio", f"{_n(txt['cabecalho_repetido'])} linhas", "ignorado",
         "descartado (não é dado)"),
        ("TXT com separador faltando (campos grudados)", f"{_n(txt['reparo_separador_faltando'])} linhas",
         "campos separados pelo formato esperado", marca("linha_reparada")),
        ("TXT com separador duplicado (`||`)", f"{_n(txt['reparo_separador_duplicado'])} linhas",
         "separador extra removido", marca("linha_reparada")),
        ("TXT de largura fixa truncado", f"{_n(txt['linha_fixa_truncada'])} linhas",
         "mantido o que deu para ler", marca("linha_truncada")),
        ("Rodapé TOTAL (TXT e Excel)", f"{_n(len(r.rodapes))} rodapés",
         "conferido contra a contagem e a soma lidas", "descartado como registro; usado na conferência"),
        ("Excel com cabeçalho entre as linhas 1 e 5 e nomes de coluna variados",
         f"{_n(excel['abas_lidas'])} abas", "cabeçalho procurado e colunas mapeadas por nome",
         "corrigido, sem perda"),
        ("Excel com aba oculta `aux` (mapa de formas)", f"{_n(excel['aba_aux_ignorada'])} abas",
         "não é pagamento", "descartado (não é dado)"),
        ("Excel com linha vazia", f"{_n(excel['linha_vazia'])} linhas", "ignorada",
         "descartado (não é dado)"),
        ("Protocolo em 1ª e 2ª via", f"{_n(r.duplicatas['par_de_vias'])} protocolos",
         "prevalece a 2ª via, com o arquivo dela", "deduplicado; a 1ª via fica só em `registros`"),
        ("Protocolo copiado (outro arquivo ou mesmo arquivo)",
         f"{_n(r.duplicatas['copia_outro_arquivo'] + r.duplicatas['copia_mesmo_arquivo'])} protocolos",
         "cópias fundidas; prevalece a com menos marcas impeditivas", "deduplicado"),
        ("Cópias da mesma via que discordam", _n(marcas_reg["conflito_entre_copias"]),
         "nenhuma escolhida", marca("conflito_entre_copias")),
        ("Registro sem protocolo", _n(marcas_reg["sem_protocolo"]), "mantido", marca("sem_protocolo")),
        ("CNPJ com letra O no lugar de 0", _n(cor["cnpj_letra_o"]),
         "trocado só se o resultado existe no cadastro", "corrigido (em `correcoes`)"),
        ("CNPJ vazio ou malformado",
         _n(cor["cnpj_pelo_nome_cnpj_ausente"] + cor["cnpj_pelo_nome_cnpj_invalido"]),
         "recuperado pelo nome, se bate com um único fornecedor do cadastro", "corrigido (em `correcoes`)"),
        ("CNPJ vazio ou malformado sem evidência para corrigir",
         _n(marcas_reg["cnpj_ausente"] + marcas_reg["cnpj_invalido"]), "mantido",
         "sinalizado (`cnpj_ausente` ou `cnpj_invalido`); não confiável, nunca é enviado"),
        ("Fornecedor fora do cadastro", _n(marcas_reg["fornecedor_fora_cadastro"]),
         "mantido; sem CC, a política escala", marca("fornecedor_fora_cadastro")),
        ("Data impossível (mês 13, 31/04, ano 0202…)", _n(marcas_reg["data_invalida"]),
         "não corrigida", marca("data_invalida")),
        ("Data vazia", _n(marcas_reg["data_ausente"]), "não corrigida", marca("data_ausente")),
        ("Valor vazio", _n(marcas_reg["valor_ausente"]), "não corrigido", marca("valor_ausente")),
        ("Valor negativo", _n(marcas_reg["valor_negativo"]), "não corrigido", marca("valor_negativo")),
        ("Valor zero", _n(marcas_reg["valor_zero"]), "não corrigido", marca("valor_zero")),
        ("Valor acima de R$ 1 milhão fora a folha (vírgula perdida)", _n(marcas_reg["valor_suspeito_x100"]),
         f"corrigido só se outra cópia confirma ({_n(cor['valor_x100_por_copia'])})",
         marca("valor_suspeito_x100")),
        ("CC vazio", _n(marcas_reg["cc_ausente"]), "a política usa o CC padrão do fornecedor",
         marca("cc_ausente")),
        ("CC em formato curto (`CCMKT01`, `MKT-03`)", _n(cor["cc_formato"]),
         "padronizado só se o código existe no cadastro", "corrigido (em `correcoes`)"),
        ("CC inexistente no cadastro (`CC-FIN-97`)", _n(marcas_reg["cc_invalido"]), "não corrigido",
         marca("cc_invalido")),
        ("Forma de pagamento com 12 grafias (Pix, TED, boleto…)", "–",
         "padronizada para PIX, TED ou BOLETO", "corrigido, sem perda"),
        ("Forma de pagamento vazia", _n(marcas_reg["forma_ausente"]), "mantida vazia",
         marca("forma_ausente")),
        ("Via não informada", _n(marcas_reg["via_ausente"]), "assumida a 1ª via", marca("via_ausente")),
        ("Nome com mojibake (UTF-8 lido como cp1252)", _n(cor["nome_mojibake"]),
         "evitado ao ler cada arquivo na sua codificação; o que restar é corrigido no nome",
         "corrigido (em `correcoes`)"),
        ("Nome com erro de digitação, truncado em 40 caracteres ou com espaços duplos", "–",
         "normalizado para comparação; o nome é achado por semelhança (rapidfuzz)",
         "mantido; o pedido usa o CNPJ"),
    ]
    return linhas


def _num(valor, casas: int = 2) -> str:
    if valor is None:
        return "—"
    texto = f"{valor:,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _n(valor: int) -> str:
    """Inteiro com ponto de milhar: 149997 -> '149.997'."""
    return f"{valor:,}".replace(",", ".")
