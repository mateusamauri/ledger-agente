"""Monta a base canônica de pagamentos.

Etapas:
1. ler    — leitores tolerantes de XML, TXT e Excel (ingestao/);
2. padronizar — cada registro ganha campos padronizados + marcas de qualidade;
   correções só acontecem com evidência e ficam registradas em `correcoes`;
3. deduplicar — um pagamento por protocolo; a 2ª via prevalece e o arquivo apontado é o dela;
   cópias servem de evidência para corrigir erro x100 e preencher campo faltante;
   cópias da MESMA via que discordam em data, valor, CNPJ ou CC -> `conflito_entre_copias`
   (não confiável, a política escala); 1ª x 2ª via diferentes não é conflito: vale a 2ª via;
4. conferir rodapés — contagem e soma lidas contra os totais declarados.

Registros com problema não são descartados: ficam marcados e com `confiavel = False`.

A leitura (etapa 1) fica em atualizacao.py, que guarda o que já leu e só lê arquivo novo ou
alterado. As etapas 2 a 4 (`montar_base`) rodam sempre sobre todos os registros: um caminho só.
"""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .cadastro import Cadastro
from .ingestao.comum import Leitura
from .normalizacao import (
    chave_nome,
    cnpj_trocando_letra_o,
    corrigir_mojibake,
    limpar_texto,
    normalizar_cc,
    normalizar_cnpj,
    normalizar_conta,
    normalizar_data,
    normalizar_forma,
    normalizar_protocolo,
    normalizar_valor,
    normalizar_via,
)

CNPJ_FOLHA = "99.122.222/0001-00"
CC_FOLHA = "CC-RH-02"
LIMITE_X100 = 1_000_000  # acima disso, fora a folha, suspeita de vírgula decimal perdida

# Marcas que tornam o registro não confiável para envio (na dúvida, nunca enviar).
# cc_ausente e fornecedor_fora_cadastro não estão aqui: a política diz o que fazer (regra 2).
MARCAS_IMPEDITIVAS = {
    "sem_protocolo", "protocolo_invalido", "registro_ilegivel", "linha_malformada",
    "linha_truncada", "data_ausente", "data_invalida", "valor_ausente", "valor_invalido",
    "valor_zero", "valor_negativo", "valor_suspeito_x100", "cnpj_ausente", "cnpj_invalido",
    "cc_invalido", "conflito_entre_copias",
}


@dataclass
class ResultadoBase:
    registros: list[dict]                 # todos os registros lidos, padronizados
    pagamentos: list[dict]                # um por protocolo (+ os sem protocolo)
    rodapes: list[dict]                   # rodapés com a conferência
    ocorrencias_leitura: dict[str, Counter]   # por formato: o que foi reparado/ignorado
    correcoes: Counter = field(default_factory=Counter)
    duplicatas: Counter = field(default_factory=Counter)


# ---------------------------------------------------------------- 2. padronizar

def padronizar(reg: dict, cad: Cadastro, correcoes_contagem: Counter | None = None) -> dict:
    """Recebe um registro bruto do leitor e devolve o registro padronizado."""
    contagem = correcoes_contagem if correcoes_contagem is not None else Counter()
    b = reg["brutos"]
    marcas = list(reg["marcas"])
    correcoes = list(reg["correcoes"])

    def marcar(marca):
        if marca and marca not in marcas:
            marcas.append(marca)

    protocolo, m = normalizar_protocolo(b["protocolo"])
    marcar(m)
    data, m = normalizar_data(b["data"])
    marcar(m)
    valor, m = normalizar_valor(b["valor"], centavos=reg["formato"] == "txt_fixo")
    marcar(m)

    favorecido = limpar_texto(b["favorecido"])
    if favorecido:
        favorecido, mudou = corrigir_mojibake(favorecido)
        if mudou:
            correcoes.append(f"nome: mojibake corrigido para '{favorecido}'")
            contagem["nome_mojibake"] += 1

    cnpj, m = normalizar_cnpj(b["cnpj"])
    if m:
        cnpj = _corrigir_cnpj(b["cnpj"], favorecido, m, cad, correcoes, contagem)
        if cnpj is None:
            marcar(m)

    nome_cadastro = cc_padrao = None
    if cnpj in cad.fornecedores:
        nome_cadastro = cad.fornecedores[cnpj]["nome"]
        cc_padrao = cad.fornecedores[cnpj]["cc_padrao"]
    elif cnpj:
        marcar("fornecedor_fora_cadastro")

    cc, m, correcao = normalizar_cc(b["centro_custo"], cad.ccs_validos)
    marcar(m)
    if correcao:
        correcoes.append(correcao)
        contagem["cc_formato"] += 1

    forma, m = normalizar_forma(b["forma"])
    marcar(m)
    via, m = normalizar_via(b["via"])
    marcar(m)
    emitido_em, _ = normalizar_data(b["emitido_em"]) if b["emitido_em"] else (None, None)
    conta, barras = normalizar_conta(b["conta_destino"])

    eh_folha = cnpj == CNPJ_FOLHA or cc == CC_FOLHA
    if valor is not None and valor > LIMITE_X100 and not eh_folha:
        marcar("valor_suspeito_x100")

    return {
        "protocolo": protocolo,
        "data": data,
        "valor": valor,
        "favorecido": favorecido,
        "chave_favorecido": chave_nome(favorecido),
        "cnpj": cnpj,
        "nome_cadastro": nome_cadastro,
        "cc": cc,
        "cc_padrao_fornecedor": cc_padrao,
        "forma": forma,
        "conta_destino": conta,
        "codigo_barras": barras,
        "via": via,
        "emitido_em": emitido_em,
        "arquivo": reg["arquivo"],
        "aba": reg["aba"],
        "linha": reg["linha"],
        "formato": reg["formato"],
        "marcas": marcas,
        "correcoes": correcoes,
        "campos_brutos": json.dumps(b, ensure_ascii=False, default=str),
    }


def _corrigir_cnpj(bruto, favorecido, marca, cad: Cadastro, correcoes, contagem) -> str | None:
    """Só corrige com evidência: (a) trocar letra O por 0 dá um CNPJ do cadastro;
    (b) o nome do favorecido bate exatamente com um único fornecedor do cadastro."""
    candidato = cnpj_trocando_letra_o(bruto)
    if candidato in cad.fornecedores:
        correcoes.append(f"cnpj: '{bruto}' -> {candidato} (letra O no lugar de 0; existe no cadastro)")
        contagem["cnpj_letra_o"] += 1
        return candidato
    pelo_nome = cad.cnpj_pelo_nome(favorecido)
    if pelo_nome:
        acao = "preenchido" if marca == "cnpj_ausente" else f"'{bruto}' corrigido"
        correcoes.append(f"cnpj: {acao} para {pelo_nome} (nome bate exatamente com o cadastro)")
        contagem[f"cnpj_pelo_nome_{marca}"] += 1
        return pelo_nome
    return None


# ---------------------------------------------------------------- 3. deduplicar

# campo -> marcas que somem se o campo for preenchido por outra cópia
_PREENCHIVEIS = {
    "data": {"data_ausente", "data_invalida"},
    "valor": {"valor_ausente", "valor_invalido"},
    "cnpj": {"cnpj_ausente", "cnpj_invalido"},
    "cc": {"cc_ausente", "cc_invalido"},
    "forma": {"forma_ausente", "forma_invalida"},
    "favorecido": set(),
    "conta_destino": set(),
    "codigo_barras": set(),
}
_COMPARADOS = ("data", "valor", "cnpj", "cc")


def deduplicar(registros: list[dict], correcoes_contagem: Counter, duplicatas: Counter) -> list[dict]:
    grupos = defaultdict(list)
    pagamentos = []
    for reg in registros:
        if reg["protocolo"]:
            grupos[reg["protocolo"]].append(reg)
        else:
            pagamentos.append(_como_pagamento(reg, [reg], "unico"))
    for grupo in grupos.values():
        if len(grupo) == 1:
            pagamentos.append(_como_pagamento(grupo[0], grupo, "unico"))
            continue
        principal, tipo = _escolher_principal(grupo)
        duplicatas[tipo] += 1
        duplicatas[f"grupos_com_{len(grupo)}_copias"] += 1
        pag = _como_pagamento(principal, grupo, tipo)
        outros = [r for r in grupo if r is not principal]
        _usar_copias_como_evidencia(pag, outros, correcoes_contagem)
        pagamentos.append(pag)
    pagamentos.sort(key=lambda p: (p["protocolo"] is None, p["protocolo"] or "", p["arquivo"],
                                   p["linha"]))
    return pagamentos


def _escolher_principal(grupo: list[dict]) -> tuple[dict, str]:
    segundas = [r for r in grupo if r["via"] == 2]
    if segundas:
        return segundas[0], "par_de_vias"
    # Cópias da mesma via: fica a com menos problemas; empate -> ordem de arquivo/linha.
    principal = min(grupo, key=lambda r: (len(set(r["marcas"]) & MARCAS_IMPEDITIVAS),
                                          r["arquivo"], r["aba"] or "", r["linha"]))
    mesmo_arquivo = len({(r["arquivo"], r["aba"]) for r in grupo}) == 1
    return principal, "copia_mesmo_arquivo" if mesmo_arquivo else "copia_outro_arquivo"


def _como_pagamento(reg: dict, grupo: list[dict], tipo: str) -> dict:
    pag = dict(reg)
    pag["marcas"] = list(reg["marcas"])
    pag["correcoes"] = list(reg["correcoes"])
    pag["observacoes"] = []
    pag["n_copias"] = len(grupo)
    pag["tipo_duplicata"] = tipo
    pag["copias"] = [_onde(r) for r in grupo if r is not reg]
    return pag


def _onde(r: dict) -> str:
    aba = f"[{r['aba']}]" if r["aba"] else ""
    return f"{r['arquivo']}{aba}:{r['linha']}"


def _usar_copias_como_evidencia(pag: dict, outros: list[dict], contagem: Counter) -> None:
    # Erro x100: o valor da principal é 100 vezes o de outra cópia -> vale o da cópia.
    for o in outros:
        if pag["valor"] and o["valor"] and abs(pag["valor"] - 100 * o["valor"]) < 0.01:
            pag["correcoes"].append(f"valor: {pag['valor']:.2f} -> {o['valor']:.2f} "
                                    f"(erro x100; confirmado pela cópia {_onde(o)})")
            pag["valor"] = o["valor"]
            _desmarcar(pag, {"valor_suspeito_x100"})
            contagem["valor_x100_por_copia"] += 1
            break
    # Campo ausente/inválido na principal e presente em outra cópia.
    for campo, marcas in _PREENCHIVEIS.items():
        if pag[campo] is not None:
            continue
        doador = next((o for o in outros if o[campo] is not None), None)
        if doador:
            pag[campo] = doador[campo]
            if campo == "cnpj":
                pag["nome_cadastro"] = doador["nome_cadastro"]
                pag["cc_padrao_fornecedor"] = doador["cc_padrao_fornecedor"]
            pag["correcoes"].append(f"{campo}: preenchido com '{doador[campo]}' "
                                    f"da cópia {_onde(doador)}")
            _desmarcar(pag, marcas)
            contagem[f"{campo}_preenchido_por_copia"] += 1
    # Cópias que discordam entre si.
    # - Mesma via: não há como saber qual está certa -> conflito, o pagamento deixa de ser confiável.
    # - 1ª x 2ª via: a 2ª via é a reemissão e prevalece; a diferença só fica anotada.
    for campo in _COMPARADOS:
        for o in outros:
            a, b = pag[campo], o[campo]
            if a is None or b is None or a == b:
                continue
            if campo == "valor" and abs(b - 100 * a) < 0.01:
                continue  # a cópia é que tem o erro x100
            if o["via"] != pag["via"]:
                pag["observacoes"].append(
                    f"{campo} da {o['via']}ª via ({_onde(o)}) difere: {b} x {a}; vale a {pag['via']}ª via"
                )
                continue
            if "conflito_entre_copias" not in pag["marcas"]:
                pag["marcas"].append("conflito_entre_copias")
            pag["observacoes"].append(f"{campo} diverge entre {_onde(pag)} e {_onde(o)}: {a} x {b}")


def _desmarcar(pag: dict, marcas: set) -> None:
    pag["marcas"] = [m for m in pag["marcas"] if m not in marcas]


# ---------------------------------------------------------------- 4. rodapés

def conferir_rodapes(registros: list[dict], rodapes: list[dict]) -> list[dict]:
    por_origem = defaultdict(list)
    for r in registros:
        por_origem[(r["arquivo"], r["aba"])].append(r)
    conferidos = []
    for rod in rodapes:
        lidos = por_origem[(rod["arquivo"], rod["aba"])]
        qtd = len(lidos)
        soma = round(sum(r["valor"] for r in lidos if r["valor"] is not None), 2)
        bate_qtd = rod["qtd_declarada"] is None or rod["qtd_declarada"] == qtd
        bate_soma = rod["soma_declarada"] is None or abs(rod["soma_declarada"] - soma) < 0.005
        conferidos.append({
            **rod,
            "qtd_lida": qtd,
            "soma_lida": soma,
            "sem_valor": sum(1 for r in lidos if r["valor"] is None),
            "diferenca_soma": None if rod["soma_declarada"] is None
            else round(rod["soma_declarada"] - soma, 2),
            "bate": bate_qtd and bate_soma,
        })
    return conferidos


# ---------------------------------------------------------------- tudo junto

def montar_base(leituras: list[tuple[str, Leitura]], cad: Cadastro) -> ResultadoBase:
    """Etapas 2 a 4 sobre todos os registros lidos. `leituras` vem na ordem dos arquivos
    (caminho relativo), que é a mesma na carga completa e na incremental."""
    correcoes = Counter()
    duplicatas = Counter()
    ocorrencias = defaultdict(Counter)
    registros, rodapes = [], []
    for _nome, leitura in leituras:
        formatos = {r["formato"].split("_")[0] for r in leitura.registros} or {"?"}
        ocorrencias[formatos.pop()].update(leitura.ocorrencias)
        rodapes.extend(leitura.rodapes)
        registros.extend(padronizar(r, cad, correcoes) for r in leitura.registros)

    pagamentos = deduplicar(registros, correcoes, duplicatas)
    for lista in (registros, pagamentos):
        for r in lista:
            r["confiavel"] = not (set(r["marcas"]) & MARCAS_IMPEDITIVAS)
    return ResultadoBase(registros, pagamentos, conferir_rodapes(registros, rodapes),
                         dict(ocorrencias), correcoes, duplicatas)


def construir_base(pasta_base: Path) -> ResultadoBase:
    """Lê tudo do zero (sem cache) e monta. Mesmas regras de leitura da carga incremental."""
    from .atualizacao import ler_tudo

    return ler_tudo(Path(pasta_base) / "comprovantes", Path(pasta_base) / "centros_de_custo.xlsx")
