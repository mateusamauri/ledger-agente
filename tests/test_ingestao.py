"""Leitores com arquivos pequenos montados à mão, um caso sujo de cada tipo."""

import openpyxl

from agente_comprovantes.tratamento.ingestao.excel import ler_excel
from agente_comprovantes.tratamento.ingestao.txt import ler_txt
from agente_comprovantes.tratamento.ingestao.xml import ler_xml

# ---------------------------------------------------------------- XML

XML_SUJO = """<?xml version="1.0" encoding="ISO-8859-1"?>
<Lote>
  <pagamento>
    <protocolo>PAG-2026-000001</protocolo>
    <dataPagamento>07-jan-2026</dataPagamento>
    <valor moeda="BRL">R$ 993,31</valor>
    <tipo>Bol.</tipo>
    <favorecido><nome>Lacerda & Pinheiro Manutenção EPP</nome><cnpj>99.300.553/0001-00</cnpj></favorecido>
    <codigoBarras>27321216251602049680340661525918481134145421638</codigoBarras>
    <centroCusto>CC-TEC-01</centroCusto>
  </pagamento>
  <pagamento>
    <segundaVia emitidoEm="10/01/2026"/>
    <protocolo>PAG-2026-000002</protocolo>
    <dataPagamento>2026-01-07</dataPagamento>
    <valor moeda="BRL">5941.69</valor>
    <tipo>PIX</tipo>
    <favorecido><nome>Litoral Comunicação S.A.</nome><cnpj>99.301.506/0001-00</cnpj></favorecido>
    <contaDestino banco="001" agencia="8932" conta="33774-4"/>
    <centroCusto>CC-MKT-01</centroCusto>
  </pagamento>
  <Registro protocolo="PAG-2026-000003" data="13/01/26" vlr="R$ 7.443,27" forma="pix" via="2" emitido="17/01/2026"><Fav cnpj="99.301.135/0001-00">Pinheiro &amp; Bastos Gráfica EPP</Fav><CC>CC-FAC-01<Conta b="001" a="9500" c="71167-0"/><Obs>x</Obs></Registro>
  <Registro protocolo="PAG-2026-000004" data="11/05"""


def test_xml_repara_bloco_e_le_os_dois_layouts(tmp_path):
    arquivo = tmp_path / "lote.xml"
    arquivo.write_bytes(XML_SUJO.encode("utf-8"))  # declara ISO-8859-1, mas é UTF-8
    leitura = ler_xml(arquivo)

    assert len(leitura.registros) == 3  # o 4º está cortado no fim do arquivo
    assert leitura.ocorrencias["bloco_incompleto_descartado"] == 1
    assert leitura.ocorrencias["encoding_declarado_divergente"] == 1

    amp, via2_v1, via2_v2 = leitura.registros
    # & sem escape: reparado, nome lido com acento correto (decodificado pelos bytes)
    assert amp["brutos"]["favorecido"] == "Lacerda & Pinheiro Manutenção EPP"
    assert "xml_reparado" in amp["marcas"]
    assert amp["brutos"]["conta_destino"].startswith("BOL:")
    assert amp["formato"] == "xml_v1" and amp["linha"] == 3

    assert via2_v1["brutos"]["via"] == "2" and via2_v1["brutos"]["emitido_em"] == "10/01/2026"
    assert via2_v1["brutos"]["conta_destino"] == "001/8932/33774-4"
    assert via2_v1["marcas"] == []

    # tag <CC> sem fechamento: reparada
    assert via2_v2["formato"] == "xml_v2"
    assert via2_v2["brutos"]["centro_custo"] == "CC-FAC-01"
    assert via2_v2["brutos"]["via"] == "2"
    assert "XML: tag <CC> sem fechamento" in via2_v2["correcoes"]


# ---------------------------------------------------------------- TXT

def test_txt_ponto_e_virgula_com_linhas_grudadas(tmp_path):
    linhas = [
        "protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via",
        "PAG-2026-000001;09-jun-2026;R$ 4.101,12;Cobalto Materiais S.A.;99.301.325/0001-00;CC-COM-01;TED;341/7387/61629-5;1",
        # data + valor grudados
        "PAG-2026-000002;10-jun-2026R$ 3.983,05;Avenida Logística ME;99.300.782/0001-00;CC-RH-01;pix;260/4241/59521-5;1",
        "",
        "protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via",
        # nome + CNPJ grudados (e CNPJ com espaço)
        "PAG-2026-000003;20/04/26;2310.92;Âmbar Logística EPP99.300.532/ 0001-00;CC-RH-04;TED;077/3501/14983-2;1",
        # protocolo + data grudados
        "PAG-2026-00000424/07/2026;10099,83;Atlântico Suprimentos Ltda;99.300.533/0001-00;CC-MKT-04;ted;001/1569/20009-4;2",
        "TOTAL;4;20494.92",
    ]
    arquivo = tmp_path / "extrato.txt"
    arquivo.write_bytes("\n".join(linhas).encode("cp1252"))
    leitura = ler_txt(arquivo)

    assert leitura.ocorrencias["encoding_cp1252"] == 1
    assert leitura.ocorrencias["cabecalho_repetido"] == 1
    assert leitura.ocorrencias["linha_vazia"] == 1
    assert leitura.ocorrencias["reparo_separador_faltando"] == 3
    assert len(leitura.registros) == 4

    _, data_valor, nome_cnpj, prot_data = (r["brutos"] for r in leitura.registros)
    assert (data_valor["data"], data_valor["valor"]) == ("10-jun-2026", "R$ 3.983,05")
    assert (nome_cnpj["favorecido"], nome_cnpj["cnpj"]) == ("Âmbar Logística EPP", "99.300.532/ 0001-00")
    assert (prot_data["protocolo"], prot_data["data"]) == ("PAG-2026-000004", "24/07/2026")
    assert "linha_reparada" in leitura.registros[1]["marcas"]
    assert leitura.rodapes == [{"arquivo": "extrato.txt", "aba": None, "linha": 8,
                                "qtd_declarada": 4, "soma_declarada": 20494.92}]


def test_txt_pipe_com_separador_duplicado_e_campo_vazio_real(tmp_path):
    linhas = [
        # '||' duplicado: um campo vazio a mais
        "2026-07-02||Cedro Produções EPP|99.300.655/0001-00|8297,51|PIX|CC-MKT-01|PAG-2026-000001|1|341/0597/14725-1",
        # campo vazio de verdade (CNPJ ausente), número certo de separadores
        "2026-07-02|Cais Construções Ltda||18252,02|Pix|CC-JUR-01|PAG-2026-000002|1|341/3966/37765-1",
        "TOTAL|2|26549.53",
    ]
    arquivo = tmp_path / "cnab.txt"
    arquivo.write_text("\n".join(linhas), encoding="utf-8")
    leitura = ler_txt(arquivo)

    duplicado, vazio = leitura.registros
    assert duplicado["brutos"]["favorecido"] == "Cedro Produções EPP"
    assert duplicado["brutos"]["protocolo"] == "PAG-2026-000001"
    assert "linha_reparada" in duplicado["marcas"]
    assert vazio["brutos"]["cnpj"] is None and vazio["marcas"] == []


def test_txt_largura_fixa_com_linha_truncada_e_negativo(tmp_path):
    normal = "20261014000000081658899300172000100BRISA MANUTENCAO LTDA                   CC-TEC-01 PAG2026139293 PIX1"
    negativo = "20260813-00000097033599300155000100QUANTUM COMERCIO LTDA                   CC-PRD-06 PAG2026000002 TED2"
    truncada = "20260121000000008456699300944000100BASTOS & CAVALCANTI TELECOM ME          CC-MKT-02"
    assert len(normal) == len(negativo) == 103
    arquivo = tmp_path / "saida.txt"
    arquivo.write_text("\n".join([normal, negativo, truncada, "99999999TOTAL 000000003"]), encoding="utf-8")
    leitura = ler_txt(arquivo)

    a, b, c = (r["brutos"] for r in leitura.registros)
    assert a == {"protocolo": "PAG2026139293", "data": "20261014", "valor": "0000000816588",
                 "favorecido": "BRISA MANUTENCAO LTDA", "cnpj": "99300172000100",
                 "centro_custo": "CC-TEC-01", "forma": "PIX", "conta_destino": None, "via": "1",
                 "emitido_em": None}
    assert b["valor"] == "-000000970335" and b["via"] == "2"
    # truncada: mantém o que está completo, descarta protocolo/forma/via cortados
    assert c["centro_custo"] == "CC-MKT-02" and c["protocolo"] is None
    assert "linha_truncada" in leitura.registros[2]["marcas"]
    assert leitura.rodapes[0]["qtd_declarada"] == 3 and leitura.rodapes[0]["soma_declarada"] is None


# ---------------------------------------------------------------- Excel

def test_excel_cabecalho_na_linha_4_todas_as_abas_menos_aux(tmp_path):
    livro = openpyxl.Workbook()
    aba = livro.active
    aba.title = "Abr-26"
    aba.append(["Relatório de pagamentos - abril/2026"])
    aba.append(["Gerado pela Tesouraria"])
    aba.append([])
    aba.append(["ID", "Dt. Pagamento", "Valor (R$)", "Fornecedor", "CNPJ/CPF", "C. Custo",
                "Meio de pagamento", "Dados bancários", "Emissão"])
    aba.append(["PAG-2026-000001", "21/04/2026", 12004.41, "Barbosa & Silva Sistemas EPP",
                "99.300.476/0001-00", "CC-FIN-04", "Transferência PIX", "341/0318/90312-5", "1ª via"])
    aba.append([None] * 9)
    aba.append([None, None, "TOTAL", None, None, 12004.41])

    # Aba "irmã" com dados diferentes, outra ordem e outros nomes de coluna
    irma = livro.create_sheet("Abr-26'")
    irma.append(["via", "protocolo", "data_pgto", "vlr", "razao_social", "cnpj", "cc", "tipo", "destino"])
    irma.append(["2ª via", "PAG-2026-000002", 46133, "R$ 1.085,09", "Bastos & Lacerda Transportes S.A.",
                 "99.300.762/0001-00", "CC-FAC-04", "Transf. TED", "341/5361/67159-0"])

    aux = livro.create_sheet("aux")
    aux.append(["forma", "codigo"])
    aux.append(["Pix", "PIX"])
    aux.sheet_state = "hidden"
    caminho = tmp_path / "Controle.xlsx"
    livro.save(caminho)

    leitura = ler_excel(caminho)
    assert len(leitura.registros) == 2
    primeiro, segundo = leitura.registros
    assert primeiro["aba"] == "Abr-26" and primeiro["linha"] == 5
    assert primeiro["brutos"]["valor"] == 12004.41 and primeiro["brutos"]["via"] == "1ª via"
    assert segundo["aba"] == "Abr-26'"
    assert segundo["brutos"]["protocolo"] == "PAG-2026-000002" and segundo["brutos"]["data"] == 46133
    assert leitura.ocorrencias["cabecalho_na_linha_4"] == 1
    assert leitura.ocorrencias["aba_aux_ignorada"] == 1
    assert leitura.ocorrencias["linha_vazia"] == 1
    assert leitura.rodapes == [{"arquivo": "Controle.xlsx", "aba": "Abr-26", "linha": 7,
                                "qtd_declarada": None, "soma_declarada": 12004.41}]
