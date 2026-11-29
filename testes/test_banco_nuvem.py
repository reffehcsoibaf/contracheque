import pytest

from contracheque import nuvem
from contracheque.banco import Banco, MesConfirmado

L = "contracheque_lancamentos_mes"
R = "contracheque_rubricas_catalogo"


def lanc(**c):
    return dict(mes_referencia="2026-11-01", descricao="Hora extra",
                valor_calculado=100, **c)


def test_salvar_cria_id_e_fila_guarda_so_a_ultima_versao():
    b = Banco()
    l = b.salvar(L, lanc())
    assert len(l["id"]) == 36
    b.salvar(L, dict(l, descricao="Outra"))
    fila = b.fila()
    assert len(fila) == 1 and fila[0]["dados"]["descricao"] == "Outra"
    assert b.listar(L)[0]["descricao"] == "Outra"


def test_excluir_substitui_o_salvar_pendente():
    b = Banco()
    l = b.salvar(L, lanc())
    b.excluir(L, l["id"])
    assert b.listar(L) == []
    assert [f["operacao"] for f in b.fila()] == ["excluir"]


def test_mes_confirmado_trava_lancamentos():
    b = Banco()
    l = b.salvar(L, lanc())
    b.salvar("contracheque_meses_confirmados", dict(mes_referencia="2026-11-01"))
    with pytest.raises(MesConfirmado):
        b.salvar(L, lanc())
    with pytest.raises(MesConfirmado):
        b.salvar(L, dict(id=l["id"], descricao="x"))
    with pytest.raises(MesConfirmado):
        b.excluir(L, l["id"])
    # outro mês continua livre
    b.salvar(L, lanc(**{}) | dict(mes_referencia="2026-12-01"))


def test_booleanos_voltam_como_bool():
    b = Banco()
    r = b.salvar(R, dict(codigo="HE", descricao="x", tipo="provento", ativo=True,
                         lancamento_recorrente=False, categoria="a", origem="manual"))
    assert r["ativo"] is True and r["lancamento_recorrente"] is False


def test_excluir_documento_leva_itens_e_divergencias():
    b = Banco()
    d = b.salvar("contracheque_documentos_oficiais", dict(
        mes_referencia="2026-11-01", nome_arquivo="a.pdf", storage_path="u/a.pdf",
        status_extracao="extraido"))
    b.salvar("contracheque_itens_oficiais", dict(documento_id=d["id"], descricao="x", valor=1))
    b.excluir("contracheque_documentos_oficiais", d["id"])
    assert b.listar("contracheque_itens_oficiais") == []


def test_substituir_tudo_recusa_com_fila_e_troca_sem_fila():
    b = Banco()
    l = b.salvar(L, lanc())
    with pytest.raises(RuntimeError):
        b.substituir_tudo({})
    b.concluir(b.fila()[0]["seq"])
    b.substituir_tudo({L: [dict(id="u1", mes_referencia="2026-10-01", descricao="d",
                                valor_calculado="12.5")]})
    linhas = b.listar(L)
    assert [x["id"] for x in linhas] == ["u1"] and linhas[0]["valor_calculado"] == 12.5


# ---- nuvem ----
class Falsa:
    def __init__(self, falhar_em=None):
        self.chamadas, self.falhar_em = [], falhar_em

    def __call__(self, url, corpo=None, cabecalhos=None, abrir=None, metodo=None):
        self.chamadas.append((metodo, url.split("/rest/v1/")[1], corpo))
        if self.falhar_em and self.falhar_em in url:
            raise nuvem.ErroServidor("500")
        return []


def nuvem_logada():
    n = nuvem.Nuvem.__new__(nuvem.Nuvem)
    n.sessao = dict(access_token="t", refresh_token="r", expires_at=9e12,
                    user_id="U", email="e")
    n.permissoes = None
    return n


def test_enviar_item_upsert_e_delete():
    n, f = nuvem_logada(), Falsa()
    b = Banco()
    r = b.salvar(R, dict(codigo="HE", descricao="x", tipo="provento", ativo=True,
                         lancamento_recorrente=False, categoria="a", origem="manual"))
    n.enviar_item(b.fila()[0], "t", f)
    metodo, rota, corpo = f.chamadas[0]
    assert metodo == "POST" and "on_conflict=id" in rota
    assert corpo["user_id"] == "U" and corpo["ativo"] is True and "created_at" not in corpo
    b.excluir(R, r["id"])
    n.enviar_item(b.fila()[0], "t", f)
    assert f.chamadas[1][0] == "DELETE" and "user_id=eq.U" in f.chamadas[1][1]


def test_sincronizar_para_no_primeiro_erro_e_nao_baixa(monkeypatch):
    n, b = nuvem_logada(), Banco()
    monkeypatch.setattr(n, "conferir_acesso", lambda t: None)
    baixou = []
    monkeypatch.setattr(n, "baixar_tudo", lambda *a: baixou.append(1) or {})
    b.salvar(L, lanc())
    b.salvar(R, dict(codigo="X", descricao="x", tipo="provento", ativo=True,
                     lancamento_recorrente=False, categoria="a", origem="manual"))
    enviados, ok = n.sincronizar(b, pedir=Falsa(falhar_em="lancamentos_mes"))
    assert (enviados, ok) == (0, False) and len(b.fila()) == 2 and not baixou
    enviados, ok = n.sincronizar(b, pedir=Falsa())
    assert (enviados, ok) == (2, True) and b.fila() == [] and baixou
