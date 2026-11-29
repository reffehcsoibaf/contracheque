"""Guia de uso e novidades: lista de assuntos e o texto do escolhido, sem
navegador. O arquivo usa "# Título" para abrir cada assunto."""
import os

import wx


class Guia(wx.Dialog):
    """Lista de assuntos e o texto do assunto escolhido, sem navegador. O arquivo
    usa "# Título" para abrir cada assunto."""

    def __init__(self, pai, titulo, arquivo):
        super().__init__(pai, title=titulo, size=(820, 560),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.assuntos = ler_assuntos(arquivo)
        rotulo = wx.StaticText(self, label="Assuntos")
        self.lista = wx.ListBox(self, name="Assuntos",
                                choices=[t for t, _ in self.assuntos])
        rotulo_texto = wx.StaticText(self, label="Texto")
        self.texto = wx.TextCtrl(self, name="Texto",
                                 style=wx.TE_MULTILINE | wx.TE_READONLY)
        lado_a = wx.BoxSizer(wx.VERTICAL)
        lado_a.Add(rotulo, 0, wx.BOTTOM, 4)
        lado_a.Add(self.lista, 1, wx.EXPAND)
        lado_b = wx.BoxSizer(wx.VERTICAL)
        lado_b.Add(rotulo_texto, 0, wx.BOTTOM, 4)
        lado_b.Add(self.texto, 1, wx.EXPAND)
        meio = wx.BoxSizer(wx.HORIZONTAL)
        meio.Add(lado_a, 1, wx.EXPAND | wx.RIGHT, 8)
        meio.Add(lado_b, 2, wx.EXPAND)
        fechar = wx.Button(self, wx.ID_CANCEL, "Fechar")
        caixa = wx.BoxSizer(wx.VERTICAL)
        caixa.Add(meio, 1, wx.EXPAND | wx.ALL, 8)
        caixa.Add(fechar, 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(caixa)
        self.Layout()
        self.lista.Bind(wx.EVT_LISTBOX, lambda e: self._mostrar())
        # Enter no assunto leva direto ao texto dele
        self.lista.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.texto.SetFocus())
        self.lista.Bind(wx.EVT_KEY_DOWN, self._tecla)
        if self.assuntos:
            self.lista.SetSelection(0)
            self._mostrar()
        self.lista.SetFocus()

    def _tecla(self, evt):
        if evt.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.texto.SetFocus()
        else:
            evt.Skip()

    def _mostrar(self):
        n = self.lista.GetSelection()
        if 0 <= n < len(self.assuntos):
            self.texto.SetValue(self.assuntos[n][1])
            self.texto.SetInsertionPoint(0)


def ler_assuntos(arquivo):
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), arquivo)
    assuntos = []
    with open(caminho, encoding="utf-8") as f:
        for linha in f:
            if linha.startswith("# "):
                assuntos.append([linha[2:].strip(), []])
            elif assuntos:
                assuntos[-1][1].append(linha.rstrip())
    return [(t, "\n".join(c).strip()) for t, c in assuntos]
