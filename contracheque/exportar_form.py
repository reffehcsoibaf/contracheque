"""Diálogo de exportação para o Controle Financeiro.

Campos do lançamento e, abaixo, a lista de itens com a categoria de cada um.
Erros aparecem no próprio diálogo e são falados.
"""
import wx

from contracheque import regras
from contracheque.formulario import Campo, Formulario

SEM_CATEGORIA = "Sem categoria"


class Exportacao(Formulario):
    def __init__(self, pai, doc, proposta, itens, listas, fala=None, aviso=""):
        self.itens = [dict(i) for i in itens]
        self.categorias = listas.get("categorias") or []
        bancos = listas.get("bancos") or []
        if bancos:
            campo_banco = Campo(
                "banco", "Banco ou cartão", "escolha",
                proposta["banco"] if proposta["banco"] in bancos else bancos[0],
                tuple((b, b) for b in bancos))
        else:
            campo_banco = Campo("banco", "Banco ou cartão", valor=proposta["banco"],
                                obrigatorio=True)
        super().__init__(
            pai, "Exportar para o Controle Financeiro",
            [Campo("data", "Data do lançamento", "data", proposta["data"],
                   obrigatorio=True),
             campo_banco,
             Campo("credor", "Credor", valor=proposta["credor"]),
             Campo("devedor", "Devedor", valor=proposta["devedor"])],
            fala, aviso, rotulo_ok="&Confirmar e enviar ao Financeiro")
        self._mostrar()

    def _extra(self, caixa):
        texto = wx.StaticText(self, label="Itens do lançamento")
        self.lista = wx.ListCtrl(self, name="Itens do lançamento",
                                 style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
                                 size=(-1, 160))
        for n, (titulo, largura, direita) in enumerate((
                ("Descrição", 240, False), ("Valor", 100, True),
                ("Categoria", 180, False))):
            self.lista.InsertColumn(
                n, titulo, width=largura,
                format=wx.LIST_FORMAT_RIGHT if direita else wx.LIST_FORMAT_LEFT)
        caixa.Add(texto, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        caixa.Add(self.lista, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.botao_categoria = wx.Button(self, label="Alterar c&ategoria do item")
        self.botao_categoria.Bind(wx.EVT_BUTTON, self._alterar)
        caixa.Add(self.botao_categoria, 0, wx.ALL, 8)
        self.lista.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._alterar)

    def _mostrar(self, foco=0):
        self.lista.DeleteAllItems()
        for n, i in enumerate(self.itens):
            self.lista.InsertItem(n, i["descricao"] or "")
            self.lista.SetItem(n, 1, regras.formatar_moeda(i["valor"]))
            self.lista.SetItem(n, 2, i.get("categoria") or SEM_CATEGORIA)
        if self.itens:
            n = min(max(foco, 0), len(self.itens) - 1)
            self.lista.Select(n)
            self.lista.Focus(n)

    def _alterar(self, _evt=None):
        n = self.lista.GetFirstSelected()
        if n < 0:
            self._dizer("Nenhum item selecionado.")
            return
        nomes = [SEM_CATEGORIA] + self.categorias
        atual = self.itens[n].get("categoria") or SEM_CATEGORIA
        dlg = Formulario(
            self, "Categoria do item",
            [Campo("categoria", "Categoria no Financeiro", "escolha",
                   atual if atual in nomes else SEM_CATEGORIA,
                   tuple((c, c) for c in nomes))], self.fala)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                escolhida = dlg.resultado["categoria"]
                self.itens[n]["categoria"] = \
                    "" if escolhida == SEM_CATEGORIA else escolhida
                self._mostrar(n)
                self._dizer("Categoria alterada.")
        finally:
            dlg.Destroy()
        self.lista.SetFocus()

    def _dizer(self, texto):
        self.erro.SetLabel(texto)
        self.Layout()
        if self.fala:
            self.fala.falar(texto, True)
