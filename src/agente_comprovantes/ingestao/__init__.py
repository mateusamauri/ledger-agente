"""Leitores das três origens de comprovantes. Quem decide o que ler é atualizacao.py."""

from .excel import ler_excel
from .txt import ler_txt
from .xml import ler_xml

LEITORES = {".xml": ler_xml, ".txt": ler_txt, ".xlsx": ler_excel}
