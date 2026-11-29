import pytest

from contracheque import nuvem as nuvem_mod
from contracheque import tabelas
from contracheque.banco import Banco

TAB, PAR = tabelas.TAB, tabelas.PAR

BUSCA = {"tipo": "INSS", "vigencia_inicio": "2026-01-01", "fonte": "gov.br",
         "faixas": [
             {"faixa_ordem": 1, "valor_de": 0, "valor_ate": 1621, "aliquota": 7.5,
              "parcela_deduzir": 0},
             {"valor_de": 1621.01, "valor_ate": None, "aliquota": "14",
              "parcela_deduzir": "24,3x"}]}


def test_faixas_da_busca_tolera_campos_faltando():
    f = tabelas.faixas_da_busca(BUSCA)
    assert [x["faixa_ordem"] for x in f] == [1, 2]
    assert f[1]["valor_ate"] is None and f[1]["aliquota"] == 14.0
    assert f[1]["parcela_deduzir"] == 0.0           # texto ilegível vira zero
    assert tabelas.faixas_da_busca({}) == []


def test_salvar_tabela_substitui_a_da_mesma_vigencia():
    b = Banco()
    tabelas.salvar_tabela(b, "INSS", "2026-01-01", tabelas.faixas_da_busca(BUSCA),
                          "gov.br")
    antigos = {f["id"] for f in b.listar(TAB)}
    outra = tabelas.salvar_tabela(b, "IRRF", "2026-01-01",
                                  tabelas.faixas_da_busca(BUSCA))
    n = tabelas.salvar_tabela(b, "INSS", "2026-01-01",
                              tabelas.faixas_da_busca(BUSCA)[:1])
    assert (outra, n) == (2, 1)
    atuais = b.listar(TAB)
    assert sorted(f["tipo"] for f in atuais) == ["INSS", "IRRF", "IRRF"]
    assert not antigos & {f["id"] for f in atuais}      # as antigas saíram
    assert all(f["fonte"] in ("gov.br", None) for f in atuais)
    excluidos = [f for f in b.fila() if f["operacao"] == "excluir"]
    assert len(excluidos) == 2


@pytest.mark.parametrize("args", [
    ("CLT", "2026-01-01", [dict(faixa_ordem=1, valor_de=0, aliquota=1)]),
    ("INSS", "", [dict(faixa_ordem=1, valor_de=0, aliquota=1)]),
    ("INSS", "2026-01-01", []),
    ("INSS", "2026-01-01", [dict(faixa_ordem=1, valor_de=0, aliquota=None)]),
])
def test_salvar_tabela_recusa_dados_incompletos(args):
    with pytest.raises(tabelas.ErroTabela):
        tabelas.salvar_tabela(Banco(), *args)


def test_salario_minimo_vira_parametro_fixo():
    b = Banco()
    p = tabelas.salvar_salario_minimo(b, 1621.0, "2026-01-01")
    assert (p["chave"], p["tipo_valor"], p["valor"]) == ("salario_minimo", "fixo", 1621)
    with pytest.raises(tabelas.ErroTabela):
        tabelas.salvar_salario_minimo(b, None, "2026-01-01")


def test_competencia_no_formato_do_worker():
    assert tabelas.competencia("2026-11-01") == "2026-11"


def test_busca_manda_o_corpo_certo_e_conta_o_uso(monkeypatch):
    enviado = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"valor": 1621, "vigencia_inicio": "2026-01-01"}'

    def abrir(pedido, timeout):
        enviado["url"], enviado["corpo"] = pedido.full_url, pedido.data
        return R()
    monkeypatch.setattr(nuvem_mod.urllib.request, "urlopen", abrir)
    n = nuvem_mod.Nuvem.__new__(nuvem_mod.Nuvem)
    n._token_valido = lambda: "tok"
    contou = []
    n.contar_uso_ia = lambda: contou.append(1)
    r = n.buscar_salario_minimo("2026-11")
    assert r["valor"] == 1621 and contou == [1]
    assert enviado["url"].endswith("/api/buscar-salario-minimo")
    assert b'"competenciaReferencia": "2026-11"' in enviado["corpo"]
