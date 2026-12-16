"""Ferramentas determinísticas que o agente (ou o decisor por regras) pode chamar.

- identificar_fornecedor(nome_citado)  -> candidatos com nota e confiança (alta/ambigua/baixa/nenhum)
- buscar_pagamentos(cnpj, ...)          -> pagamentos da base deduplicada (2ª via já prevalece)
- consultar_solicitante(id_pedido)      -> nome e área, sempre do cadastro
- checar_permissao(area, pagamento)     -> regras 1 e 2 da política

Nenhuma ferramenta decide a ação: elas só garantem os fatos. Quem decide é politica.py.

Troca de base sem reiniciar: a cada pedido, `conferir_versao()` lê o versao.json publicado ao
lado do pagamentos.parquet. Se a versão mudou, recarrega os pagamentos e o cadastro. Nada do
cadastro fica guardado entre versões (nem a área do solicitante, que vem sempre do cadastro).
"""

import json
import re
import threading
from collections import Counter
from datetime import date
from pathlib import Path

import duckdb
from rapidfuzz import fuzz

from ..tratamento.base import CC_FOLHA, CNPJ_FOLHA
from ..tratamento.cadastro import Cadastro, carregar_cadastro
from ..tratamento.normalizacao import chave_nome

AREAS_FOLHA = {"RH", "Finanças"}

# Cortes da comparação aproximada (fuzz.ratio, 0 a 100), medidos nos 811 nomes citados que não
# batem exato com o cadastro:
#   - erro de digitação: primeira palavra >= 88,9 e nome inteiro >= 96,8;
#   - inexistente mais parecido: "Marujo" ~ "Araujo" = 83,3 (nome inteiro <= 72,3).
CORTE_SUPERIOR = 88.0  # primeira palavra: acima disto, pode ser alta
CORTE_INFERIOR = 80.0  # primeira palavra: abaixo disto, nenhum
CORTE_NOME_INTEIRO = 90.0  # o nome inteiro precisa confirmar para ser alta
MARGEM_EMPATE = 2.0  # dois candidatos a menos de 2 pontos: ambíguo -> baixa

# Sufixo societário no fim do nome (já em chave_nome: maiúsculas, sem acento). "Praça Logística"
# sem sufixo pode ser a ME, a Ltda ou a S.A.: o nome-base é o mesmo.
SUFIXO = re.compile(r"\s+(ME|LTDA|S\.?\s?A\.?|SA|EPP|EIRELI)\.?$")


def nome_base(chave: str) -> str:
    """O nome sem o sufixo societário: 'PRACA LOGISTICA ME' -> 'PRACA LOGISTICA'."""
    return SUFIXO.sub("", chave)


class Ferramentas:
    def __init__(self, cad: Cadastro, caminho_pagamentos: Path, pedidos: list[dict] | None = None):
        self.caminho_pagamentos = Path(caminho_pagamentos)
        self._trava_db = threading.Lock()  # o agente roda pedidos em paralelo; uma consulta por vez
        self.pedidos = {p["id_pedido"]: p for p in (pedidos or [])}
        self.info_base = self._ler_versao() or {}
        self._carregar(cad)

    # ------------------------------------------------------------ versão da base

    def _ler_versao(self) -> dict | None:
        try:
            return json.loads((self.caminho_pagamentos.parent / "versao.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def _carregar(self, cad: Cadastro) -> None:
        """Abre uma conexão nova com os pagamentos publicados e remonta o que depende do cadastro."""
        db = duckdb.connect()
        db.execute("CREATE TABLE pagamentos AS SELECT * FROM read_parquet(?)", [str(self.caminho_pagamentos)])
        with self._trava_db:
            self.cad, self.db = cad, db
            self.referencias = self._montar_referencias()

    @property
    def versao_base(self) -> str | None:
        return self.info_base.get("versao_base")

    def conferir_versao(self) -> bool:
        """Chamada no início de cada pedido. Se a base publicada mudou, troca para a nova."""
        info = self._ler_versao()
        chave = lambda v: (v.get("versao_base"), v.get("atualizada_em"))  # noqa: E731
        if not info or chave(info) == chave(self.info_base):
            return False
        cadastro = Path(info["cadastro"]) if info.get("cadastro") else None
        cad = carregar_cadastro(cadastro) if cadastro and cadastro.is_file() else self.cad
        self._carregar(cad)
        self.info_base = info
        return True

    # ------------------------------------------------------------ 1. identificar_fornecedor

    def _montar_referencias(self) -> list[dict]:  # chamada com a trava do banco
        """Nomes conhecidos: o cadastro + os fornecedores fora do cadastro que aparecem nos
        pagamentos (com o nome mais frequente em cada CNPJ)."""
        refs = [
            {
                "chave": chave_nome(f["nome"]),
                "nome": f["nome"],
                "cnpj": cnpj,
                "cadastrado": True,
                "especial": cnpj.startswith("99.1"),
            }
            for cnpj, f in self.cad.fornecedores.items()
        ]
        fora = self.db.execute("""
            SELECT cnpj, favorecido FROM pagamentos
            WHERE list_contains(marcas, 'fornecedor_fora_cadastro')""").fetchall()
        nomes_por_cnpj: dict[str, Counter] = {}
        for cnpj, nome in fora:
            nomes_por_cnpj.setdefault(cnpj, Counter())[nome] += 1
        for cnpj, nomes in nomes_por_cnpj.items():
            nome = nomes.most_common(1)[0][0]
            refs.append(
                {
                    "chave": chave_nome(nome),
                    "nome": nome,
                    "cnpj": cnpj,
                    "cadastrado": False,
                    "especial": False,
                }
            )
        return refs

    def identificar_fornecedor(self, nome_citado: str | None, so_cadastro: bool = False) -> dict:
        """Ordem: (1) nome exato; (2) nome curto de fornecedor especial, por palavra inteira;
        (3) erro de digitação: primeira palavra parecida E nome inteiro confirmando.

        so_cadastro=True ignora os nomes que só aparecem nos pagamentos. É o que a resposta ao
        solicitante pode usar: ela não pode depender do que existe na base de pagamentos.
        """
        referencias = [r for r in self.referencias if r["cadastrado"]] if so_cadastro else self.referencias
        chave = chave_nome(nome_citado)
        if not chave:
            return _identificacao("nenhum", "sem nome citado", [])

        exatos = [r for r in referencias if r["chave"] == chave]
        if exatos:
            return _identificacao("alta", "nome exato", [_cand(r, 100, 100) for r in exatos])

        padrao = re.compile(rf"(?<![\w&]){re.escape(chave)}(?![\w&])")
        curtos = [r for r in referencias if r["especial"] and padrao.search(r["chave"])]
        if len(curtos) == 1:
            return _identificacao("alta", "nome curto de fornecedor especial", [_cand(curtos[0], 100, 100)])
        if len(curtos) > 1:
            return _identificacao(
                "baixa", "nome curto casa com mais de um especial", [_cand(r, 100, 100) for r in curtos]
            )

        primeira = chave.split()[0]
        candidatos = []
        for r in referencias:
            nota_palavra = fuzz.ratio(primeira, r["chave"].split()[0])
            if nota_palavra >= CORTE_INFERIOR:
                candidatos.append(_cand(r, nota_palavra, fuzz.ratio(chave, r["chave"])))
        candidatos.sort(key=lambda c: (c["nota_nome"], c["nota_primeira_palavra"]), reverse=True)
        if not candidatos:
            return _identificacao("nenhum", f"nenhuma primeira palavra com nota >= {CORTE_INFERIOR:.0f}", [])

        melhor = candidatos[0]
        if melhor["nota_primeira_palavra"] >= CORTE_SUPERIOR and melhor["nota_nome"] >= CORTE_NOME_INTEIRO:
            if len(candidatos) > 1 and candidatos[1]["nota_nome"] >= melhor["nota_nome"] - MARGEM_EMPATE:
                return _identificacao("baixa", "dois fornecedores quase empatados", candidatos[:5])
            # citado sem sufixo ("Praça Logística") e o cadastro tem o mesmo nome com sufixos
            # diferentes (ME, Ltda, S.A.): não dá para saber qual; o Ledger pergunta
            if not SUFIXO.search(chave):
                base = nome_base(chave_nome(melhor["nome"]))
                irmaos = [r for r in referencias if nome_base(r["chave"]) == base]
                if len(irmaos) > 1:
                    irmaos.sort(key=lambda r: r["nome"])
                    metodo = "nome sem sufixo: mais de um fornecedor com esse nome"
                    return _identificacao("ambigua", metodo, [_cand(r, 100, 100) for r in irmaos])
            return _identificacao("alta", "erro de digitação confirmado pelo nome inteiro", candidatos[:5])
        return _identificacao(
            "baixa", "zona cinzenta: parecido, mas sem confirmação suficiente", candidatos[:5]
        )

    # ------------------------------------------------------------ 2. buscar_pagamentos

    def buscar_pagamentos(
        self,
        cnpj: str | None = None,
        data: date | None = None,
        mes: int | None = None,
        data_inicio: date | None = None,
        data_fim: date | None = None,
        valor_exato: float | None = None,
        valor_aproximado: float | None = None,
        tolerancia: float | None = None,
        forma: str | None = None,
        folha: bool = False,
        ordenar_por: str | None = None,
        sentido: str = "crescente",
        protocolo: str | None = None,
    ) -> list[dict]:
        """Pagamentos da base deduplicada que atendem aos filtros informados.

        Intervalo (data_inicio/data_fim) serve para "semana do dia 10", "início de março"...
        Folha: busca pelo CC-RH-02 ou pelo CNPJ da folha e pelo mês de referência.
        Protocolo citado no pedido ("PAG-2026-000123"): filtra por ele; o CNPJ fica opcional.
        Devolve também os não confiáveis (campo `confiavel`); quem decide é a política.
        ordenar_por ("data" ou "valor") e sentido ("crescente" ou "decrescente"): a ordem da lista
        devolvida. Sem ordenar_por, a ordem é por data e protocolo. Registros sem o campo da
        ordenação (data ou valor vazios) vão para o fim, nos dois sentidos. Nada é cortado: a
        lista traz todos os que batem com os filtros.
        """
        if ordenar_por is not None and ordenar_por not in ORDENACOES:
            raise ValueError(f"ordenar_por deve ser um de {ORDENACOES}")
        if sentido not in SENTIDOS:
            raise ValueError(f"sentido deve ser um de {SENTIDOS}")
        condicoes, params = [], []
        if folha:
            condicoes.append("(cnpj = ? OR cc = ?)")
            params += [CNPJ_FOLHA, CC_FOLHA]
        elif cnpj:
            condicoes.append("cnpj = ?")
            params.append(cnpj)
        elif not protocolo:
            return []
        if protocolo:
            condicoes.append("protocolo = ?")
            params.append(protocolo.strip().upper())
        if data and not folha:
            condicoes.append("data = ?")
            params.append(data)
        if mes:
            condicoes.append("month(data) = ?")
            params.append(mes)
        if data_inicio and not folha:
            condicoes.append("data >= ?")
            params.append(data_inicio)
        if data_fim and not folha:
            condicoes.append("data <= ?")
            params.append(data_fim)
        if valor_exato is not None:
            condicoes.append("abs(valor - ?) < 0.005")
            params.append(valor_exato)
        if valor_aproximado is not None:
            condicoes.append("abs(valor - ?) <= ?")
            params += [valor_aproximado, tolerancia if tolerancia is not None else 500]
        if forma and not folha:
            condicoes.append("forma = ?")
            params.append(forma)
        sql = f"SELECT * FROM pagamentos WHERE {' AND '.join(condicoes)} ORDER BY data, protocolo"
        with self._trava_db:
            cursor = self.db.execute(sql, params)
            colunas = [c[0] for c in cursor.description]
            linhas = cursor.fetchall()
        achados = [dict(zip(colunas, linha, strict=True)) for linha in linhas]
        return ordenar(achados, ordenar_por, sentido) if ordenar_por else achados

    # ------------------------------------------------------------ 3. consultar_solicitante

    def consultar_solicitante(self, id_pedido: str) -> dict | None:
        """Nome e área de quem pediu, sempre do cadastro VIGENTE (procurado pelo e-mail)."""
        pedido = self.pedidos.get(id_pedido)
        email = (pedido or {}).get("email")
        if not email:
            return None
        for s in self.cad.solicitantes:
            if (s.get("email") or "").lower() == email.lower():
                return {"nome": s["nome"], "email": s["email"], "area": s["area"]}
        return None

    # ------------------------------------------------------------ 4. checar_permissao

    def checar_permissao(self, area: str | None, pagamento: dict) -> dict:
        return checar_permissao(self.cad, area, pagamento)


def checar_permissao(cad: Cadastro, area: str | None, pagamento: dict) -> dict:
    """Regra 1: folha só para RH e Finanças. Regra 2: só a área dona do CC; sem CC, vale o CC
    padrão do fornecedor; fornecedor fora do cadastro e sem CC -> sem permissão."""
    if not area:
        return _permissao(False, "solicitante fora do cadastro", None, None)
    if pagamento.get("cc") == CC_FOLHA or pagamento.get("cnpj") == CNPJ_FOLHA:
        ok = area in AREAS_FOLHA
        return _permissao(
            ok, "folha: só RH e Finanças" if not ok else "folha: área autorizada", CC_FOLHA, "RH"
        )
    cc = pagamento.get("cc")
    origem = "CC do pagamento"
    if not cc:
        if "cc_invalido" in (pagamento.get("marcas") or []):
            return _permissao(False, "CC do pagamento não existe no cadastro", None, None)
        cc = pagamento.get("cc_padrao_fornecedor")
        origem = "CC padrão do fornecedor (pagamento sem CC)"
        if not cc:
            return _permissao(False, "pagamento sem CC e fornecedor fora do cadastro", None, None)
    dona = cad.area_do_cc.get(cc)
    if dona is None:
        return _permissao(False, f"CC {cc} não existe no cadastro", cc, None)
    if dona != area:
        return _permissao(False, f"o centro de custo {cc} pertence a {dona}", cc, dona)
    return _permissao(True, f"área dona do {cc} ({origem})", cc, dona)


# ------------------------------------------------------------ auxiliares


ORDENACOES = ("data", "valor")
SENTIDOS = ("crescente", "decrescente")


def ordenar(achados: list[dict], campo: str, sentido: str = "crescente") -> list[dict]:
    """Ordena pelo campo; empate desempata pelo protocolo. Sem o campo (vazio) vai para o fim."""
    com = [p for p in achados if p.get(campo) is not None]
    sem = [p for p in achados if p.get(campo) is None]
    com.sort(key=lambda p: str(p.get("protocolo") or ""))
    com.sort(key=lambda p: p[campo], reverse=sentido == "decrescente")  # sort estável
    return com + sem


def _cand(ref: dict, nota_palavra: float, nota_nome: float) -> dict:
    return {
        "cnpj": ref["cnpj"],
        "nome": ref["nome"],
        "cadastrado": ref["cadastrado"],
        "nota_primeira_palavra": round(nota_palavra, 1),
        "nota_nome": round(nota_nome, 1),
    }


def _identificacao(confianca: str, metodo: str, candidatos: list[dict]) -> dict:
    return {"confianca": confianca, "metodo": metodo, "candidatos": candidatos}


def _permissao(permitido: bool, motivo: str, cc: str | None, area_dona: str | None) -> dict:
    return {"permitido": permitido, "motivo": motivo, "cc_usado": cc, "area_dona": area_dona}
