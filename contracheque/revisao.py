"""Revisão do que a IA leu do contracheque oficial.

Um diálogo só: campos do documento, depois a lista de itens com Adicionar,
Editar e Remover. Erros aparecem dentro do diálogo e são falados.
"""
import wx

from contracheque import formatos, regras
from contracheque.formulario import Campo, Formulario

TIPOS = (("provento", "Provento"), ("desconto", "Desconto"))


def campos_do_documento(cab):
    return [
        Campo("mes", "Mês de referência (mm/aaaa)", "mes", cab.get("mes"),
              obrigatorio=True),
        Campo("data_pagamento", "Data de pagamento", "data",
              cab.get("data_pagamento")),
        Campo("nome_empregador", "Empregador", valor=cab.get("nome_empregador")),
        Campo("nome_funcionario", "Funcionário", valor=cab.get("nome_funcionario")),
        Campo("total_proventos", "Total de proventos", "numero",
              cab.get("total_proventos")),
        Campo("total_descontos", "Total de descontos", "numero",
              cab.get("total_descontos")),
        Campo("pagamento_liquido", "Pagamento líquido", "numero",
              cab.get("pagamento_liquido"))]


def campos_do_item(item, rubricas):
    item = item or {}
    return [
        Campo("rubrica_codigo", "Código da rubrica",
              valor=item.get("rubrica_codigo")),
        Campo("descricao", "Descrição", valor=item.get("descricao"),
              obrigatorio=True),
        Campo("tipo", "Tipo", "escolha", item.get("tipo") or "provento", TIPOS),
        Campo("quantidade", "Quantidade", "numero", item.get("quantidade")),
        Campo("valor", "Valor", "numero", item.get("valor"))]


class Revisao(Formulario):
    def __init__(self, pai, cab, itens, rubricas, aviso, fala=None):
        self.itens = [dict(i) for i in itens]
        self.rubricas = rubricas
        self.codigos = {r["codigo"] for r in rubricas}
        super().__init__(pai, "Revisar contracheque oficial",
                         campos_do_documento(cab), fala, aviso,
                         rotulo_ok="&Confirmar e salvar itens")
        self._mostrar_itens()

    # ---- lista de itens ----
    def _extra(self, caixa):
        texto = wx.StaticText(self, label="Itens do contracheque")
        self.lista = wx.ListCtrl(self, name="Itens do contracheque",
                                 style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
                                 size=(-1, 160))
        for n, (titulo, largura, direita) in enumerate((
                ("Código", 70, False), ("Descrição", 220, False),
                ("Tipo", 80, False), ("Qtd", 60, True), ("Valor", 100, True),
                ("Obs", 100, False))):
            self.lista.InsertColumn(
                n, titulo, width=largura,
                format=wx.LIST_FORMAT_RIGHT if direita else wx.LIST_FORMAT_LEFT)
        caixa.Add(texto, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        caixa.Add(self.lista, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        botoes = wx.BoxSizer(wx.HORIZONTAL)
        self.botoes = {}
        for chave, rotulo, acao in (
                ("adicionar", "&Adicionar item", self._adicionar),
                ("editar", "&Editar item", self._editar),
                ("remover", "&Remover item", self._remover)):
            b = wx.Button(self, label=rotulo)
            b.Bind(wx.EVT_BUTTON, acao)
            botoes.Add(b, 0, wx.RIGHT, 8)
            self.botoes[chave] = b
        caixa.Add(botoes, 0, wx.ALL, 8)
        self.lista.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._editar)
        self.lista.Bind(wx.EVT_KEY_DOWN, self._tecla)

    def _tecla(self, evt):
        if evt.GetKeyCode() == wx.WXK_DELETE:
            self._remover()
        else:
            evt.Skip()

    def _mostrar_itens(self, foco=None):
        self.lista.Freeze()
        try:
            self.lista.DeleteAllItems()
            for n, i in enumerate(self.itens):
                cod = i.get("rubrica_codigo") or ""
                obs = "código novo" if cod and cod not in self.codigos else ""
                linha = (cod, i["descricao"], dict(TIPOS)[i["tipo"]],
                         "" if i.get("quantidade") is None
                         else formatos.texto_numero(i["quantidade"]),
                         regras.formatar_moeda(i["valor"]), obs)
                self.lista.InsertItem(n, linha[0])
                for col, t in enumerate(linha[1:], 1):
                    self.lista.SetItem(n, col, t)
        finally:
            self.lista.Thaw()
        if self.itens:
            n = min(max(foco if foco is not None else 0, 0), len(self.itens) - 1)
            self.lista.Select(n)
            self.lista.Focus(n)

    def _formulario_item(self, titulo, item):
        dlg = Formulario(self, titulo, campos_do_item(item, self.rubricas),
                         self.fala)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            r = dlg.resultado
        finally:
            dlg.Destroy()
        return dict(rubrica_codigo=r["rubrica_codigo"], descricao=r["descricao"],
                    tipo=r["tipo"], quantidade=r["quantidade"],
                    valor=r["valor"] or 0.0)

    def _adicionar(self, _evt=None):
        novo = self._formulario_item("Novo item", None)
        if novo:
            self.itens.append(novo)
            self._mostrar_itens(len(self.itens) - 1)
            self._dizer("Item adicionado.")
        self.lista.SetFocus()

    def _editar(self, _evt=None):
        n = self.lista.GetFirstSelected()
        if n < 0:
            self._dizer("Nenhum item selecionado.")
            return
        novo = self._formulario_item("Editar item", self.itens[n])
        if novo:
            self.itens[n] = novo
            self._mostrar_itens(n)
            self._dizer("Item salvo.")
        self.lista.SetFocus()

    def _remover(self, _evt=None):
        n = self.lista.GetFirstSelected()
        if n < 0:
            self._dizer("Nenhum item selecionado.")
            return
        del self.itens[n]
        self._mostrar_itens(n)
        self._dizer("Item removido.")
        self.lista.SetFocus()

    def _dizer(self, texto):
        self.erro.SetLabel(texto)
        self.Layout()
        if self.fala:
            self.fala.falar(texto, True)

    # ---- confirmação ----
    def _ao_confirmar(self, evt):
        if not self.itens:
            self._falhar(self.botoes["adicionar"],
                         "Adicione ao menos um item antes de confirmar.")
            return
        super()._ao_confirmar(evt)
