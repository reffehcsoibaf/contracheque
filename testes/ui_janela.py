"""Teste de interface da janela principal. Rodar na área de trabalho oculta:

    python testes\\rodar_oculto.py <python.exe> testes\\ui_janela.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["CONTRACHEQUE_DADOS"] = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "temp_teste")

import ctypes

import wx

from contracheque import janela as jan
from contracheque.banco import Banco
from contracheque.formulario import Campo, Formulario

U32 = ctypes.windll.user32
GW_HWNDNEXT, GW_CHILD = 2, 5
falhas = []


def conferir(condicao, texto):
    print(("ok   " if condicao else "FALHA"), texto)
    if not condicao:
        falhas.append(texto)


class NuvemFalsa:
    sessao = None
    email = ""

    def sair(self):
        pass


def filhos(janela):
    h = U32.GetWindow(janela.GetHandle(), GW_CHILD)
    saida = []
    while h:
        saida.append(h)
        h = U32.GetWindow(h, GW_HWNDNEXT)
    return saida


def texto_de(h):
    n = U32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    U32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def semear(b):
    b.salvar("contracheque_salario_base", dict(valor=2200, vigencia_inicio="2026-01-01"))
    b.salvar("contracheque_rubricas_catalogo", dict(
        codigo="HE", descricao="Hora extra", tipo="provento", ativo=True,
        categoria="outros_proventos", origem="manual",
        lancamento_recorrente=True, unidade_calculo="salario_por_hora"))
    b.salvar("contracheque_rubricas_catalogo", dict(
        codigo="AL", descricao="Alimentação", tipo="provento", ativo=True,
        categoria="vale_refeicao_alimentacao", origem="manual",
        lancamento_recorrente=True, unidade_calculo="valor_fixo_evento"))
    for tipo, de, ate, aliq, ded in (("INSS", 0, 1500, 7.5, 0),
                                     ("INSS", 1500.01, 9999, 14, 90),
                                     ("IRRF", 0, 2428.8, 0, 0),
                                     ("IRRF", 2428.81, 99999, 27.5, 896)):
        b.salvar("contracheque_tabelas_oficiais", dict(
            tipo=tipo, vigencia_inicio="2026-01-01", faixa_ordem=1 if de == 0 else 2,
            valor_de=de, valor_ate=ate, aliquota=aliq, parcela_deduzir=ded))
    b.salvar("contracheque_parametros_calculo", dict(
        chave="carga_horaria_mensal", descricao="x", tipo_valor="fixo",
        valor=220, vigencia_inicio="2026-01-01"))


def principal():
    app = wx.App(False)
    b = Banco()
    semear(b)
    j = jan.Janela(b, NuvemFalsa())
    j.mes = "2026-11-01"
    j.campo_mes.ChangeValue("11/2026")
    j.recarregar()
    j.Show()

    conferir(j.abas.GetPageCount() == 5, "cinco abas")

    # menu de conta: sem login oferece entrar; logado mostra quem e só desconectar
    j._atualizar_menu_conta()
    conferir(j._item_entrar.IsEnabled() and not j._item_desconectar.IsEnabled()
             and j._item_entrar.GetItemLabel() == "Entrar com o Google",
             "menu sem login: entrar ligado, desconectar desligado")
    j.nuvem.sessao, j.nuvem.email = {"user_id": "u"}, "fabio@x.com"
    j._atualizar_menu_conta()
    conferir(not j._item_entrar.IsEnabled() and j._item_desconectar.IsEnabled()
             and "fabio@x.com" in j._item_entrar.GetItemLabel(),
             "menu logado: mostra o e-mail e não oferece entrar")
    j.nuvem.sessao, j.nuvem.email = None, ""
    conferir(j.lista_lanc.GetItemCount() == 0, "mês sem lançamentos")
    conferir("Mês em aberto" in j.status_mes.GetLabel(), "status do mês em aberto")

    # rótulo antes do campo, na ordem real das janelas
    ordem = filhos(j._pag_lanc)
    rotulo = next(h for h in ordem if texto_de(h) == "Lançamentos registrados")
    seguinte = U32.GetWindow(rotulo, GW_HWNDNEXT)
    conferir(seguinte == j.lista_lanc.GetHandle(),
             "rótulo 'Lançamentos registrados' logo antes da lista")

    # novo lançamento pelo formulário real (confirmado sozinho)
    original = jan.Formulario

    class Automatico(original):
        valores = {}

        def ShowModal(self):
            for chave, texto in self.valores.items():
                ctrl = self.controles[chave]
                if isinstance(ctrl, wx.Choice):
                    ctrl.SetStringSelection(texto)
                else:
                    ctrl.SetValue(texto)
            self._ao_confirmar(None)
            return wx.ID_OK if self.resultado else wx.ID_CANCEL
    jan.Formulario = Automatico
    def preparar(**por_chave):
        Automatico.valores = por_chave
    preparar(rubrica_codigo="HE — Hora extra", data_evento="12/11/2026",
             quantidade="2")
    j._novo_lancamento()
    conferir(j.lista_lanc.GetItemCount() == 1, "lançamento criado")
    l = j._lanc[0]
    conferir(l["descricao"] == "Hora extra", "descrição vem da rubrica")
    conferir(abs(l["valor_calculado"] - 20.0) < 0.01,
             "valor calculado: 2200/220*2 = 20,00 (veio %r)" % l["valor_calculado"])
    conferir(len(b.fila()) >= 1, "alteração entrou na fila")
    conferir("Hora extra" in j.texto_recorrentes.GetValue(), "recorrentes do mês")
    conferir("Proventos lançados: R$ 20,00" in j.texto_resumo.GetValue(),
             "resumo com os proventos")
    conferir("INSS" in j.texto_resumo.GetValue() and "IRRF" in j.texto_resumo.GetValue(),
             "resumo traz INSS e IRRF")

    # confirmar o mês trava
    jan.wx.MessageBox = lambda *a, **k: wx.YES
    j._alternar_confirmacao()
    conferir(not j.botoes_lanc["novo"].IsEnabled(), "mês confirmado desliga Novo")
    conferir("Reabrir" in j.botoes_lanc["confirmar"].GetLabel(), "botão vira Reabrir")
    j._excluir_lancamento()
    conferir(j.lista_lanc.GetItemCount() == 1, "mês confirmado não deixa excluir")
    j._alternar_confirmacao()
    conferir(j.botoes_lanc["novo"].IsEnabled(), "reabrir libera Novo")

    # editar mantém o id; excluir
    preparar(descricao="Hora extra dia 12")
    j.lista_lanc.Select(0)
    j._editar_lancamento()
    conferir(j._lanc[0]["id"] == l["id"] and j._lanc[0]["descricao"] == "Hora extra dia 12",
             "edição mantém o id")
    j._excluir_lancamento()
    conferir(j.lista_lanc.GetItemCount() == 0, "lançamento excluído")

    # navegação de mês
    j.mudar_mes(1)
    conferir(j.mes == "2026-12-01" and j.campo_mes.GetValue() == "12/2026",
             "próximo mês")
    j.campo_mes.SetValue("03/2027")
    j._ir_ao_mes(wx.CommandEvent())
    conferir(j.mes == "2027-03-01", "digitar o mês")

    # configurações
    j.escolha_secao.SetSelection(3)
    j._mostrar_secao(True)
    conferir(j.lista_config.GetItemCount() == 2, "duas rubricas na configuração")
    conferir(j.lista_config.GetColumnCount() == 5, "colunas da seção Rubricas")
    j.escolha_secao.SetSelection(1)
    j._mostrar_secao(True)
    conferir(j.lista_config.GetItemCount() == 1, "valores por evento: só a rubrica de valor fixo")
    Automatico.valores = {"codigo": "Alimentação (AL)", "valor": "12,50"}
    j._novo_valor_evento()
    conferir(j.lista_config.GetItemCount() == 1 and
             "12,50" in j.lista_config.GetItemText(0, 1), "valor por evento salvo")
    j.escolha_secao.SetSelection(5)
    j._mostrar_secao(True)
    conferir(j.lista_config.GetItemCount() == 4, "tabelas oficiais listadas")

    # fila: a nuvem falsa não tem sessão, então nada tenta sincronizar
    conferir(len(b.fila()) > 0, "fila guardada sem sessão")
    j.Close()
    del app
    return 0


def formulario():
    app = wx.App(False)
    f = wx.Frame(None)
    dlg = Formulario(f, "Teste", [
        Campo("a", "Nome", obrigatorio=True),
        Campo("n", "Valor", "numero"),
        Campo("m", "Mês", "mes", "2026-11-01"),
        Campo("e", "Tipo", "escolha", "b", (("a", "A"), ("b", "B")))])
    ordem = filhos(dlg)
    primeiro_campo = dlg.controles["a"].GetHandle()
    anterior = None
    for h in ordem:
        if h == primeiro_campo:
            break
        anterior = h
    conferir(anterior is not None and texto_de(anterior).startswith("Nome"),
             "rótulo logo antes do campo (ordem real)")
    dlg.controles["n"].SetValue("1.234,5")
    dlg._ao_confirmar(None)
    conferir(dlg.erro.GetLabel().startswith("Preencha"), "obrigatório vazio avisa no formulário")
    dlg.controles["a"].SetValue("x")
    dlg.controles["m"].SetValue("13/2026")
    dlg._ao_confirmar(None)
    conferir("inválido" in dlg.erro.GetLabel(), "mês inválido avisa")
    dlg.controles["m"].SetValue("12/2026")
    try:
        dlg._ao_confirmar(None)
    except Exception:
        pass
    conferir(dlg.resultado.get("n") == 1234.5 and dlg.resultado.get("m") == "2026-12-01"
             and dlg.resultado.get("e") == "b", "valores convertidos: %r" % dlg.resultado)
    campo_data(dlg)
    f.Destroy()
    del app


def campo_data(dlg):
    """Campo de data como no Controle Financeiro: barras sozinhas, setas rolam, fala."""
    from contracheque.campo_data import CampoData

    class Fala:
        ditas = []

        def falar(self, texto, interromper=False):
            self.ditas.append(texto)

    fala = Fala()
    campo = CampoData(dlg, "", fala)
    for digito in "25102026":
        campo.SetInsertionPointEnd()
        campo.WriteText(digito)
    conferir(campo.GetValue() == "25/10/2026", "data: barras entram sozinhas: %r" % campo.GetValue())
    conferir(fala.ditas and fala.ditas[-1] == "25 de outubro de 2026, domingo",
             "data: completa é falada por extenso: %r" % fala.ditas)
    campo.rolar(1)
    conferir(campo.GetValue() == "26/10/2026", "data: seta para cima soma um dia")
    campo.mudar_parte(1)
    campo.rolar(-1)
    conferir(campo.GetValue() == "26/09/2026", "data: seta para a direita muda para o mês")
    campo.ChangeValue("251026")
    campo.ProcessWindowEvent(wx.FocusEvent(wx.wxEVT_KILL_FOCUS))
    conferir(campo.GetValue() == "25/10/2026", "data: 251026 ganha o formato completo ao sair")
    campo.ChangeValue("")
    campo.rolar(1)
    conferir(campo.GetValue() == __import__("datetime").date.today().strftime("%d/%m/%Y"),
             "data: vazio rola a partir de hoje")


class NuvemDocs:
    """Faz de conta de rede: guarda o que seria enviado."""
    sessao = {"user_id": "u"}
    email = "a@b"

    def __init__(self, leitura, erro_ia=None):
        self.leitura, self.erro_ia, self.enviados = leitura, erro_ia, []

    def sair(self):
        self.sessao = None

    def checar_acesso_documentos(self):
        pass

    def caminho_novo_documento(self, nome):
        return "u/1-" + nome

    def enviar_arquivo(self, caminho, dados, mime):
        self.enviados.append(caminho)

    def ler_contracheque(self, dados):
        from contracheque import nuvem as n
        if self.erro_ia:
            raise n.ErroLeituraIA(self.erro_ia)
        return self.leitura

    def contar_uso_ia(self):
        pass

    criados = None

    def listas_financeiro(self):
        return dict(categorias=["Salário", "Impostos"], bancos=["Caixa", "Nubank"])

    def excluir_lancamento_financeiro(self, lid):
        self.excluidos.append(lid)

    def criar_lancamento_financeiro(self, lancamento, itens):
        self.criados = (lancamento, itens)
        return 91

    def registrar_opcoes_financeiro(self, opcoes):
        pass

    excluidos = []

    def buscar_tabela_oficial(self, tipo, competencia):
        self.buscou = (tipo, competencia)
        return {"tipo": tipo, "vigencia_inicio": "2026-01-01", "fonte": "gov.br",
                "faixas": [{"faixa_ordem": 1, "valor_de": 0, "valor_ate": 1621,
                            "aliquota": 7.5, "parcela_deduzir": 0},
                           {"faixa_ordem": 2, "valor_de": 1621.01,
                            "valor_ate": None, "aliquota": 14}]}

    def buscar_salario_minimo(self, competencia):
        return {"valor": 1621, "vigencia_inicio": "2026-01-01", "fonte": "gov.br"}


def revisao_e_documentos():
    import contracheque.revisao as rev
    from contracheque.revisao import Revisao

    app = wx.App(False)
    quadro = wx.Frame(None)
    rubricas = [dict(codigo="HE", descricao="Hora extra")]
    cab = dict(mes="2026-10-01", data_pagamento="2026-11-05",
               nome_empregador="Empresa X", nome_funcionario="Fulano",
               total_proventos=None, total_descontos=None, pagamento_liquido=None)
    itens = [dict(rubrica_codigo="ZZ", descricao="Algo", tipo="provento",
                  quantidade=None, valor=10.0)]
    dlg = Revisao(quadro, cab, itens, rubricas, "Lido automaticamente.")

    # rótulo da lista logo antes dela, na ordem real das janelas
    rotulo = next(h for h in filhos(dlg) if texto_de(h) == "Itens do contracheque"
                  and h != dlg.lista.GetHandle())
    conferir(U32.GetWindow(rotulo, GW_HWNDNEXT) == dlg.lista.GetHandle(),
             "revisão: rótulo 'Itens do contracheque' logo antes da lista")
    conferir(dlg.lista.GetItemText(0, 5) == "código novo",
             "revisão: código fora do catálogo marcado como novo")

    class Item(Formulario):
        valores = {}

        def ShowModal(self):
            for chave, texto in self.valores.items():
                ctrl = self.controles[chave]
                (ctrl.SetStringSelection if isinstance(ctrl, wx.Choice)
                 else ctrl.SetValue)(texto)
            self._ao_confirmar(None)
            return wx.ID_OK if self.resultado else wx.ID_CANCEL
    rev.Formulario = Item
    Item.valores = {"descricao": "Hora extra", "rubrica_codigo": "HE",
                    "valor": "40,00", "quantidade": "2"}
    dlg._adicionar()
    conferir(dlg.lista.GetItemCount() == 2 and dlg.itens[1]["valor"] == 40.0,
             "revisão: item adicionado")
    conferir(dlg.lista.GetItemText(1, 5) == "", "revisão: código conhecido sem marca")
    Item.valores = {"descricao": "Hora extra 2"}
    dlg.lista.Select(1)
    dlg._editar()
    conferir(dlg.itens[1]["descricao"] == "Hora extra 2", "revisão: item editado")
    dlg.lista.Select(0)
    dlg._remover()
    conferir(len(dlg.itens) == 1, "revisão: item removido")
    dlg._remover()
    dlg.lista.Select(0)
    dlg._remover()
    dlg._ao_confirmar(None)
    conferir(dlg.erro.GetLabel().startswith("Adicione ao menos"),
             "revisão: sem itens avisa no próprio diálogo")
    conferir(not dlg.resultado, "revisão: sem itens não fecha")
    dlg.Destroy()

    # ---- janela: enviar, ler, revisar, rever, excluir ----
    import tempfile
    leitura = {"mesReferencia": "2026-10", "dataPagamento": "2026-11-05",
               "totalProventos": 2240, "_provedor": "gemini", "itens": [
                   {"codigo": "HE", "descricao": "Hora extra", "tipo": "provento",
                    "quantidade": 2, "valor": 40},
                   {"codigo": "", "descricao": "Salário", "tipo": "provento",
                    "valor": 2200},
                   {"codigo": "", "descricao": "INSS", "tipo": "desconto",
                    "valor": 180}]}
    pasta = os.path.join(os.environ["CONTRACHEQUE_DADOS"], "pdfs")
    os.makedirs(pasta, exist_ok=True)
    pdf = os.path.join(pasta, "outubro.pdf")
    with open(pdf, "wb") as f:
        f.write(b"%PDF-1.4 teste")

    b = Banco()
    semear(b)
    for item in b.fila():       # só interessa a fila do que o teste faz
        b.concluir(item["seq"])
    nuvem = NuvemDocs(leitura)
    j = jan.Janela(b, nuvem)
    j.mes = "2026-11-01"
    j.recarregar()
    j.Show()
    j._em_segundo_plano = lambda trabalho, fim: fim(*_rodar(trabalho))
    j._escolher_pdf = lambda: pdf
    vistos = []

    class Auto(Revisao):
        def ShowModal(self):
            vistos.append((self.GetTitle(), [i["descricao"] for i in self.itens]))
            self._ao_confirmar(None)
            return wx.ID_OK if self.resultado else wx.ID_CANCEL
    jan.Revisao = Auto

    j._enviar_pdf()
    docs = b.listar(jan.DOC)
    conferir(len(docs) == 1 and docs[0]["status_extracao"] == "confirmado",
             "documento enviado, lido e confirmado")
    conferir(nuvem.enviados == ["u/1-outubro.pdf"], "PDF foi para o armazenamento")
    conferir(docs[0]["mes_referencia"] == "2026-10-01"
             and abs(docs[0]["pagamento_liquido"] - 2060) < 0.01,
             "mês e líquido (proventos 2240 - descontos 180)")
    conferir(len(b.listar(jan.ITE, documento_id=docs[0]["id"])) == 3,
             "três itens gravados")
    conferir(vistos and vistos[0][1] == ["Hora extra", "Salário", "INSS"],
             "revisão abriu com os itens da IA")
    conferir(j.lista_oficial.GetItemCount() == 1
             and j.lista_oficial.GetItemText(0, 2) == "Confirmado",
             "lista mostra 'Confirmado'")
    conferir(j.lista_originais.GetItemCount() == 1, "aba de originais lista o documento")
    conferir([f["tabela"] for f in b.fila()] == [jan.DOC] + [jan.ITE] * 3,
             "fila: documento antes dos itens")
    conferir(j.botoes_oficial["enviar"].IsEnabled(), "botões voltam a ficar ativos")

    j.lista_oficial.Select(0)
    vistos.clear()
    j._revisar_documento()
    conferir(vistos and len(vistos[0][1]) == 3, "rever abre com os itens salvos")
    conferir(len(b.listar(jan.ITE)) == 3, "rever não duplica os itens")

    # a IA falha: o documento fica, sem abrir a revisão
    nuvem.erro_ia = "IA fora do ar"
    vistos.clear()
    j._enviar_pdf()
    conferir(len(b.listar(jan.DOC)) == 2 and not vistos,
             "falha da IA mantém o documento e não abre a revisão")
    conferir("IA fora do ar" in j.GetStatusBar().GetStatusText(),
             "motivo da falha aparece na barra de status")

    # abrir o original usa a cópia local
    abertos = []
    jan.os.startfile = abertos.append
    j.lista_originais.Select(0)
    j._abrir_original()
    conferir(len(abertos) == 1 and os.path.exists(abertos[0]), "abrir original")
    destino = os.path.join(pasta, "copia.pdf")
    j._escolher_destino = lambda nome: destino
    j._salvar_original()
    conferir(os.path.exists(destino), "salvar cópia do original")

    # exportar para o Financeiro (o documento confirmado, não o que falhou)
    n_conf = next(n for n in range(j.lista_oficial.GetItemCount())
                  if j.lista_oficial.GetItemText(n, 2) == "Confirmado")
    j.lista_oficial.Select(n_conf)
    visto_exp = []

    class AutoExp(jan.Exportacao):
        def ShowModal(self):
            visto_exp.append([i["descricao"] for i in self.itens])
            conferir(self.controles["banco"].GetStringSelection() == "Caixa",
                     "exportação: banco sugerido")
            rotulo = next(h for h in filhos(self) if texto_de(h)
                          == "Itens do lançamento" and h != self.lista.GetHandle())
            conferir(U32.GetWindow(rotulo, GW_HWNDNEXT) == self.lista.GetHandle(),
                     "exportação: rótulo da lista logo antes dela")
            self.controles["data"].SetValue("05/11/2026")
            self.lista.Select(0)
            self.itens[0]["categoria"] = "Salário"
            self._ao_confirmar(None)
            return wx.ID_OK if self.resultado else wx.ID_CANCEL
    jan.Exportacao = AutoExp
    j._exportar_documento()
    conferir(visto_exp and len(visto_exp[0]) == 3, "exportação abriu com os itens")
    lanc, itens_enviados = nuvem.criados
    conferir(lanc["data_origem"] == "2026-11-05" and lanc["pago"] is True
             and abs(lanc["valor"] - 2060) < 0.01 and lanc["banco"] == "Caixa",
             "lançamento enviado ao Financeiro")
    conferir(sorted(i["valor"] for i in itens_enviados) == [-180, 40, 2200],
             "itens com sinal (desconto negativo)")
    conferir(j._docs[n_conf]["financeiro_lancamento_id"] == 91,
             "vínculo com o lançamento guardado")
    conferir(j.lista_oficial.GetItemText(n_conf, 2) == "Confirmado, exportado",
             "lista mostra 'exportado'")
    j.lista_oficial.Select(n_conf)
    j._exportar_documento()
    conferir(nuvem.excluidos == [91], "exportar de novo apaga o anterior")
    # categorias do Financeiro (configurações)
    j.escolha_secao.SetStringSelection("Categorias no Financeiro")
    j._mostrar_secao(True)
    conferir(j.lista_config.GetItemCount() == len(jan.resumos.ROTULOS_CATEGORIA),
             "seção 'Categorias no Financeiro' lista todas")
    jan.Formulario = type("F", (jan.Formulario,), {"ShowModal": lambda self: (
        self.controles["categoria"].SetValue("Salário"),
        self._ao_confirmar(None), wx.ID_OK)[-1]})
    j._editar_mapa("salario_base")
    conferir(jan.exportacao.mapa_categorias(b).get("salario_base") == "Salário",
             "categoria do Financeiro mapeada")

    # buscar tabela e salário mínimo com IA
    j._formulario = lambda titulo, campos: dict(tipo="INSS", mes="2026-11-01")
    vistas = []

    class AutoTab(jan.RevisaoTabela):
        def ShowModal(self):
            vistas.append((len(self.faixas), self.erro.GetLabel()))
            rotulo = next(h for h in filhos(self) if texto_de(h) == "Faixas da tabela"
                          and h != self.lista.GetHandle())
            conferir(U32.GetWindow(rotulo, GW_HWNDNEXT) == self.lista.GetHandle(),
                     "tabela: rótulo da lista logo antes dela")
            self._ao_confirmar(None)
            return wx.ID_OK if self.resultado else wx.ID_CANCEL
    jan.RevisaoTabela = AutoTab
    j._buscar_tabela()
    conferir(nuvem.buscou == ("INSS", "2026-11"), "busca de tabela pediu o mês certo")
    conferir(vistas and vistas[0][0] == 2, "revisão da tabela abriu com as faixas")
    faixas_salvas = b.listar(jan.TAB, tipo="INSS", vigencia_inicio="2026-01-01")
    conferir(len(faixas_salvas) == 2 and faixas_salvas[0]["fonte"] == "gov.br",
             "tabela salva com a fonte")
    conferir(j.botoes_config["tabela_ia"].IsEnabled(), "botão de busca disponível")

    class AutoMin(jan.Formulario):
        def ShowModal(self):
            self._ao_confirmar(None)
            return wx.ID_OK if self.resultado else wx.ID_CANCEL
    jan.Formulario = AutoMin
    j._buscar_minimo()
    minimos = [p for p in b.listar(jan.PAR) if p["chave"] == "salario_minimo"]
    conferir(minimos and minimos[-1]["valor"] == 1621, "salário mínimo salvo")

    # excluir
    jan.wx.MessageBox = lambda *a, **k: wx.YES
    j.lista_oficial.Select(0)
    antes = len(b.listar(jan.DOC))
    j._excluir_documento()
    conferir(len(b.listar(jan.DOC)) == antes - 1, "documento excluído")

    # sem conta: avisa e não faz nada
    nuvem.sessao = None
    j._enviar_pdf()
    conferir("Entre com o Google" in j.GetStatusBar().GetStatusText(),
             "sem conta: pede para entrar")
    j.Close()
    quadro.Destroy()
    del app


def _rodar(trabalho):
    try:
        return trabalho(), None
    except Exception as e:
        return None, e


if __name__ == "__main__":
    formulario()
    principal()
    revisao_e_documentos()
    print("FALHAS: %d" % len(falhas))
    sys.exit(1 if falhas else 0)
