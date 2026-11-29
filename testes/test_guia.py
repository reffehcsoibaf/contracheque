"""Guia, novidades e versão: o que o instalador e o atualizador esperam achar."""
import re

from contracheque import __version__, atualizacao
from contracheque.ajuda import ler_assuntos
from ferramentas import publicar


def test_guia_e_novidades_tem_assuntos():
    assert len(ler_assuntos("guia.txt")) >= 8
    assert ler_assuntos("novidades.txt")[0][0] == "Versão " + __version__


def test_versao_no_formato_da_tag():
    assert atualizacao.como_tupla(__version__)
    assert re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,2}\.\d+", __version__)


def test_notas_da_release_trazem_as_novidades_da_versao():
    notas = publicar.montar_notas(__version__, "ab" * 32)
    assert "Primeira versão" in notas or publicar.novidades(__version__) in notas
    assert atualizacao.novidades_do_corpo(notas) == \
        publicar.novidades(__version__)
