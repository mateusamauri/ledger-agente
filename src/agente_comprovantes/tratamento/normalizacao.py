"""Padronização de campos dos comprovantes.

Cada função recebe o valor bruto (texto, número ou data, conforme a origem) e devolve
o valor padronizado e, se houver, uma marca de qualidade. Nenhuma função "inventa" dado:
quando não dá para interpretar com segurança, devolve None e uma marca.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

ANO_BASE = 2026  # todos os pagamentos da base são de 2026

MESES = {
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}

# Excel guarda datas como número de dias desde 30/12/1899.
_EPOCA_EXCEL = date(1899, 12, 30)


# ---------------------------------------------------------------- texto e nomes

def corrigir_mojibake(texto: str) -> tuple[str, bool]:
    """Desfaz UTF-8 lido como cp1252 (ex.: 'ManutenÃ§Ã£o' -> 'Manutenção').

    Só aceita a troca se o resultado decodificar sem erro; senão devolve o original.
    """
    if not re.search("[ÃÂ][\u0080-ÿŒ-™]", texto):
        return texto, False
    try:
        return texto.encode("cp1252").decode("utf-8"), True
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto, False


def limpar_texto(valor) -> str | None:
    """Converte para texto, tira espaços das pontas e espaços repetidos. Vazio vira None."""
    if valor is None:
        return None
    texto = re.sub(r"\s+", " ", str(valor)).strip()
    return texto or None


def chave_nome(nome: str | None) -> str | None:
    """Chave de comparação de nomes: maiúsculas, sem acento, espaços simples.

    'Âmbar  Produções Ltda' e 'AMBAR PRODUCOES LTDA' dão a mesma chave.
    """
    if not nome:
        return None
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sem_acento).strip().upper() or None


# ---------------------------------------------------------------- protocolo

def normalizar_protocolo(valor) -> tuple[str | None, str | None]:
    """'PAG-2026-000123' ou 'PAG2026000123' -> 'PAG-2026-000123'."""
    texto = limpar_texto(valor)
    if texto is None:
        return None, "sem_protocolo"
    m = re.fullmatch(r"PAG-?(\d{4})-?(\d{6})", texto.upper().replace(" ", ""))
    if not m:
        return None, "protocolo_invalido"
    return f"PAG-{m.group(1)}-{m.group(2)}", None


def numero_protocolo(protocolo: str | None) -> int | None:
    return int(protocolo[-6:]) if protocolo else None


# ---------------------------------------------------------------- datas

def normalizar_data(valor) -> tuple[date | None, str | None]:
    """Aceita date/datetime, número serial do Excel e os textos vistos na base:
    DD/MM/AAAA, DD/MM/AA, AAAA-MM-DD, DD-mmm-AAAA (mês em português) e AAAAMMDD.

    Datas impossíveis (mês 13, 31/04, mês 'xxx') ou fora de 2026 viram data_invalida.
    """
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None, "data_ausente"
    if isinstance(valor, datetime):
        return _conferir_ano(valor.date())
    if isinstance(valor, date):
        return _conferir_ano(valor)
    if isinstance(valor, int | float):
        if 20000 < valor < 80000:  # faixa plausível de serial do Excel
            return _conferir_ano(_EPOCA_EXCEL + timedelta(days=int(valor)))
        return None, "data_invalida"

    texto = str(valor).strip().lower()
    try:
        if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto):
            d = date(int(m[3]), int(m[2]), int(m[1]))
        elif m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2})", texto):
            d = date(2000 + int(m[3]), int(m[2]), int(m[1]))
        elif m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", texto):
            d = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := re.fullmatch(r"(\d{1,2})-([a-zç]{3})-(\d{4})", texto):
            if m[2] not in MESES:
                return None, "data_invalida"
            d = date(int(m[3]), MESES[m[2]], int(m[1]))
        elif m := re.fullmatch(r"(\d{4})(\d{2})(\d{2})", texto):
            d = date(int(m[1]), int(m[2]), int(m[3]))
        else:
            return None, "data_invalida"
    except ValueError:  # 31/04, mês 13, ano 0...
        return None, "data_invalida"
    return _conferir_ano(d)


def _conferir_ano(d: date) -> tuple[date | None, str | None]:
    if d.year != ANO_BASE:
        return None, "data_invalida"
    return d, None


# ---------------------------------------------------------------- valores

def normalizar_valor(valor, centavos: bool = False) -> tuple[float | None, str | None]:
    """Converte valores como 'R$ 1.234,56', '1234,56', '1234.56', 1234.56 ou centavos.

    Regra para texto: com ponto e vírgula, o ponto é milhar e a vírgula é decimal;
    só com vírgula, ela é decimal; só com um ponto seguido de 1 ou 2 dígitos, ele é decimal;
    outros pontos são milhar. Devolve marcas valor_ausente, valor_invalido, valor_zero
    e valor_negativo. A marca de erro x100 depende de contexto e fica em base.py.
    """
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None, "valor_ausente"
    if isinstance(valor, int | float) and not isinstance(valor, bool):
        numero = Decimal(str(valor))
    else:
        texto = str(valor).replace("R$", "").replace(" ", "").strip()
        if "," in texto and "." in texto:
            texto = texto.replace(".", "").replace(",", ".")
        elif "," in texto:
            texto = texto.replace(",", ".")
        elif texto.count(".") == 1 and len(texto.split(".")[1]) in (1, 2):
            pass  # ponto decimal: '1234.56'
        else:
            texto = texto.replace(".", "")
        try:
            numero = Decimal(texto)
        except InvalidOperation:
            return None, "valor_invalido"
    if centavos:
        numero = numero / 100
    resultado = float(round(numero, 2))
    if resultado == 0:
        return resultado, "valor_zero"
    if resultado < 0:
        return resultado, "valor_negativo"
    return resultado, None


# ---------------------------------------------------------------- CNPJ

def formatar_cnpj(digitos: str) -> str:
    return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"


def normalizar_cnpj(valor) -> tuple[str | None, str | None]:
    """Devolve o CNPJ no formato 99.999.999/9999-99, ou None com marca.

    Não corrige nada: letra O no lugar de zero ou dígito faltando viram cnpj_invalido.
    A correção, quando houver evidência, é feita em base.py.
    """
    texto = limpar_texto(valor)
    if texto is None:
        return None, "cnpj_ausente"
    digitos = re.sub(r"[.\-/\s]", "", texto)
    if not re.fullmatch(r"\d{14}", digitos):
        return None, "cnpj_invalido"
    return formatar_cnpj(digitos), None


def cnpj_trocando_letra_o(valor) -> str | None:
    """Candidato a CNPJ trocando a letra O por zero. Só é usado se existir no cadastro."""
    texto = limpar_texto(valor)
    if not texto or not re.search("[Oo]", texto):
        return None
    cnpj, marca = normalizar_cnpj(re.sub("[Oo]", "0", texto))
    return cnpj if marca is None else None


# ---------------------------------------------------------------- centro de custo

def normalizar_cc(valor, ccs_validos: set[str]) -> tuple[str | None, str | None, str | None]:
    """'CCMKT01', 'MKT-03', 'cc-jur-03' -> 'CC-MKT-01' etc.

    Devolve (cc, marca, correcao). Um CC bem formado que não existe no cadastro
    (ex.: CC-FIN-97) vira cc_invalido e não é corrigido.
    """
    texto = limpar_texto(valor)
    if texto is None:
        return None, "cc_ausente", None
    bruto = texto.upper().replace(" ", "")
    m = re.fullmatch(r"(?:CC)?-?([A-Z]{2,3})-?(\d{2})", bruto)
    if not m:
        return None, "cc_invalido", None
    cc = f"CC-{m[1]}-{m[2]}"
    if cc not in ccs_validos:
        return None, "cc_invalido", None
    correcao = f"centro de custo '{texto}' padronizado para {cc}" if cc != texto else None
    return cc, None, correcao


# ---------------------------------------------------------------- forma, via, conta

def normalizar_forma(valor) -> tuple[str | None, str | None]:
    """12 grafias ('Transferência PIX', 'Transf. TED', 'Bol.', 'boleto bancário'...) -> PIX/TED/BOLETO."""
    chave = chave_nome(limpar_texto(valor))
    if chave is None:
        return None, "forma_ausente"
    if "PIX" in chave:
        return "PIX", None
    if "TED" in chave:
        return "TED", None
    if chave.startswith("BOL"):
        return "BOLETO", None
    return None, "forma_invalida"


def normalizar_via(valor) -> tuple[int, str | None]:
    """'1', '2', '1ª via', '2ª via' -> 1 ou 2. Sem informação, assume 1ª via e marca."""
    texto = limpar_texto(valor)
    if texto is None:
        return 1, "via_ausente"
    if texto.startswith("2"):
        return 2, None
    if texto.startswith("1"):
        return 1, None
    return 1, "via_invalida"


def normalizar_conta(valor) -> tuple[str | None, str | None]:
    """Separa conta de destino ('001/1706/12631-5') de código de barras ('BOL:4374...').

    Devolve (conta_destino, codigo_barras).
    """
    texto = limpar_texto(valor)
    if texto is None:
        return None, None
    if texto.upper().startswith("BOL:"):
        return None, texto[4:].strip() or None
    if re.fullmatch(r"\d{40,}", texto):
        return None, texto
    return texto, None


def ultimos_digitos_conta(conta: str | None, n: int = 4) -> str | None:
    """Os n últimos dígitos da conta (o que a política permite mostrar)."""
    if not conta:
        return None
    digitos = re.sub(r"\D", "", conta)
    return digitos[-n:] if digitos else None
