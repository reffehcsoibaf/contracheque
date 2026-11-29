"""Revisão de uma tabela oficial (INSS ou IRRF) achada pela IA, ou digitada.

Mesmo desenho da revisão do contracheque: campos no alto, lista de faixas e
os botões Adicionar, Editar e Remover. Erros aparecem dentro do diálogo.
"""
import wx

from contracheque import formatos
from contracheque.formulario import Campo, Formulario
from contracheque.tabelas import TIPOS


def campos_da_faixa(f):
    f = f or {}
    return [
        Campo("faixa_ordem", "Ordem da faixa", "numero", f.get("faixa_ordem"),
              obrigatorio=True),
        Campo("valor_de", "Valor inicial (de)", "numero", f.get("valor_de"),
              obrigatorio=True),
        Campo("valor_ate", "Valor final (até; vazio = sem teto)", "numero",
              f.get("valor_ate")),
        Campo("aliquota", "Alíquota (%)", "numero", f.get("aliquota"),
              obrigatorio=True),
        Campo("parcela_deduzir", "Parcela a deduzir", "numero",
              f.get("parcela_deduzir") or 0.0)]


class RevisaoTabela(Formulario):
    def __init__(self, pai, tipo, vigencia, faixas, aviso, fala=None):
        self.faixas = [dict(f) for f in faixas]
        super().__init__(
            pai, "Revisar tabela oficial",
            [Campo("tipo", "Tabela", "escolha", tipo, TIPOS),
             Campo("vigencia_inicio", "Vigente desde (dd/mm/aaaa)", "data",
                   vigencia, obrigatorio=True)],
            fala, aviso, rotulo_ok="&Confirmar e salvar tabela")
        self._mostrar()

    def _extra(self, caixa):
        texto = wx.StaticText(self, label="Faixas da tabela")
        self.lista = wx.ListCtrl(self, name="Faixas da tabela",
                                 style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
                                 size=(-1, 160))
        for n, (titulo, largura) in enumerate((
                ("Faixa", 50), ("De", 100), ("Até", 100), ("Alíquota", 80),
                ("Deduzir", 100))):
            self.lista.InsertColumn(
                n, titulo, width=largura,
                format=wx.LIST_FORMAT_LEFT if n == 0 else wx.LIST_FORMAT_RIGHT)
        caixa.Add(texto, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        caixa.Add(self.lista, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        botoes = wx.BoxSizer(wx.HORIZONTAL)
        self.botoes = {}
        for chave, rotulo, acao in (
                ("adicionar", "&Adicionar faixa", self._adicionar),
                ("editar", "&Editar faixa", self._editar),
                ("remover", "&Remover faixa", self._remover)):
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

    def _mostrar(self, foco=0):
        self.faixas.sort(key=lambda f: f["faixa_ordem"])
        self.lista.DeleteAllItems()
        num = lambda v: "sem teto" if v is None else formatos.texto_numero(v)
        for n, f in enumerate(self.faixas):
            self.lista.InsertItem(n, str(int(f["faixa_ordem"])))
            for col, t in enumerate((num(f["valor_de"]), num(f.get("valor_ate")),
                                     formatos.texto_numero(f["aliquota"]) + "%",
                                     formatos.texto_numero(
                                         f.get("parcela_deduzir") or 0)), 1):
                self.lista.SetItem(n, col, t)
        if self.faixas:
            n = min(max(foco, 0), len(self.faixas) - 1)
            self.lista.Select(n)
            self.lista.Focus(n)

    def _formulario_faixa(self, titulo, faixa):
        dlg = Formulario(self, titulo, campos_da_faixa(faixa), self.fala)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            r = dlg.resultado
        finally:
            dlg.Destroy()
        return dict(faixa_ordem=int(r["faixa_ordem"]), valor_de=r["valor_de"],
                    valor_ate=r["valor_ate"], aliquota=r["aliquota"],
                    parcela_deduzir=r["parcela_deduzir"] or 0.0)

    def _adicionar(self, _evt=None):
        proxima = max((f["faixa_ordem"] for f in self.faixas), default=0) + 1
        nova = self._formulario_faixa("Nova faixa", dict(faixa_ordem=proxima))
        if nova:
            self.faixas.append(nova)
            self._mostrar(len(self.faixas) - 1)
            self._dizer("Faixa adicionada.")
        self.lista.SetFocus()

    def _editar(self, _evt=None):
        n = self.lista.GetFirstSelected()
        if n < 0:
            self._dizer("Nenhuma faixa selecionada.")
            return
        nova = self._formulario_faixa("Editar faixa", self.faixas[n])
        if nova:
            self.faixas[n] = nova
            self._mostrar(n)
            self._dizer("Faixa salva.")
        self.lista.SetFocus()

    def _remover(self, _evt=None):
        n = self.lista.GetFirstSelected()
        if n < 0:
            self._dizer("Nenhuma faixa selecionada.")
            return
        del self.faixas[n]
        self._mostrar(n)
        self._dizer("Faixa removida.")
        self.lista.SetFocus()

    def _dizer(self, texto):
        self.erro.SetLabel(texto)
        self.Layout()
        if self.fala:
            self.fala.falar(texto, True)

    def _ao_confirmar(self, evt):
        if not self.faixas:
            self._falhar(self.botoes["adicionar"],
                         "Adicione ao menos uma faixa antes de confirmar.")
            return
        super()._ao_confirmar(evt)
