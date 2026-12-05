"""Máscara e rolagem das datas: mesmas regras do Controle Financeiro para Windows."""
import pytest

from contracheque import formatos


@pytest.mark.parametrize("texto,esperado", [
    ("2", "2"), ("25", "25/"), ("25/1", "25/1"), ("2510", "25/10/"),
    ("25/10/2", "25/10/2"), ("25102026", "25/10/2026"), ("251020269", "25/10/2026")])
def test_barras_entram_sozinhas(texto, esperado):
    assert formatos.formatar_digitacao(texto) == esperado


@pytest.mark.parametrize("iso,parte,passo,esperado", [
    ("2026-10-31", 0, 1, "2026-11-01"), ("2026-01-01", 0, -1, "2025-12-31"),
    ("2026-01-31", 1, 1, "2026-02-28"), ("2026-12-15", 1, 1, "2027-01-15"),
    ("2028-02-29", 2, 1, "2029-02-28"), ("2026-10-25", 2, -1, "2025-10-25")])
def test_rolar_data(iso, parte, passo, esperado):
    assert formatos.rolar_data(iso, parte, passo) == esperado


def test_data_por_extenso():
    assert formatos.data_por_extenso("2026-10-31") == "31 de outubro de 2026, sábado"
