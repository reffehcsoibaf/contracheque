"""Formulário genérico em janela de diálogo.

O rótulo de cada campo nasce ANTES do campo: é o que o leitor de tela e o Tab
seguem. Os erros aparecem no próprio formulário (e são falados), sem caixas
de mensagem que tirem o foco.
"""
from dataclasses import dataclass

import wx

from contracheque import formatos
from contracheque.campo_data import CampoData


@dataclass
class Campo:
    chave: str
    rotulo: str
    tipo: str = "texto"     # texto, numero, data, mes, escolha, marca, longo
    valor: object = None
    opcoes: tuple = ()      # escolha: ((valor, texto), ...)
    obrigatorio: bool = False
    ajuda: str = ""


def rotulado(painel, caixa, rotulo, criar):
    """Cria o rótulo e, logo depois, o campo; devolve o campo."""
    texto = wx.StaticText(painel, label=rotulo)
    campo = criar()
    campo.SetName(rotulo)
    caixa.Add(texto, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
    caixa.Add(campo, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
    return campo


class Formulario(wx.Dialog):
    def __init__(self, pai, titulo, campos, fala=None, aviso="",
                 rotulo_ok="&Salvar"):
        super().__init__(pai, title=titulo,
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.campos, self.fala, self.controles = campos, fala, {}
        self.resultado = {}
        caixa = wx.BoxSizer(wx.VERTICAL)
        if aviso:
            caixa.Add(wx.StaticText(self, label=aviso), 0, wx.ALL, 8)
        for c in campos:
            self.controles[c.chave] = self._criar(c, caixa)
        self._extra(caixa)
        self.erro = wx.StaticText(self, label="")
        caixa.Add(self.erro, 0, wx.ALL, 8)
        botoes = wx.BoxSizer(wx.HORIZONTAL)
        self.botao_ok = wx.Button(self, wx.ID_OK, rotulo_ok)
        self.botao_ok.SetDefault()
        botoes.Add(self.botao_ok, 0, wx.RIGHT, 8)
        botoes.Add(wx.Button(self, wx.ID_CANCEL, "Cancelar"))
        caixa.Add(botoes, 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizerAndFit(caixa)
        self.SetMinSize((420, -1))
        self.SetEscapeId(wx.ID_CANCEL)
        self.botao_ok.Bind(wx.EVT_BUTTON, self._ao_confirmar)
        primeiro = next(iter(self.controles.values()), None)
        if primeiro:
            primeiro.SetFocus()

    def _extra(self, caixa):
        """Gancho para quem herda: controles depois dos campos."""

    def _criar(self, c, caixa):
        rotulo = c.rotulo + (" (obrigatório)" if c.obrigatorio else "")
        if c.tipo == "marca":
            campo = wx.CheckBox(self, label=c.rotulo)
            campo.SetValue(bool(c.valor))
            caixa.Add(campo, 0, wx.ALL, 8)
            return campo
        if c.tipo == "escolha":
            def criar():
                escolha = wx.Choice(self, choices=[t for _, t in c.opcoes])
                chaves = [v for v, _ in c.opcoes]
                escolha.SetSelection(chaves.index(c.valor) if c.valor in chaves
                                     else 0)
                return escolha
            return rotulado(self, caixa, rotulo, criar)
        texto = {"numero": lambda v: formatos.texto_numero(v),
                 "data": formatos.texto_data,
                 "mes": formatos.texto_mes}.get(c.tipo, lambda v: v or "")(c.valor)
        estilo = wx.TE_MULTILINE if c.tipo == "longo" else 0
        if c.tipo == "data":
            # Igual ao Controle Financeiro: só números, barras sozinhas, setas rolam
            return rotulado(self, caixa, rotulo,
                            lambda: CampoData(self, str(texto), self.fala))
        campo = rotulado(self, caixa, rotulo, lambda: wx.TextCtrl(
            self, value=str(texto), style=estilo,
            size=(-1, 70) if c.tipo == "longo" else wx.DefaultSize))
        if c.tipo == "mes":
            campo.SetHint("mm/aaaa")
        return campo

    def _ao_confirmar(self, _evt):
        saida = {}
        for c in self.campos:
            ctrl = self.controles[c.chave]
            try:
                if c.tipo == "marca":
                    saida[c.chave] = ctrl.GetValue()
                    continue
                if c.tipo == "escolha":
                    saida[c.chave] = c.opcoes[ctrl.GetSelection()][0]
                    continue
                bruto = ctrl.GetValue().strip()
                conversor = {"numero": formatos.ler_numero,
                             "data": formatos.ler_data,
                             "mes": formatos.ler_mes}.get(c.tipo, lambda t: t or None)
                valor = conversor(bruto)
            except ValueError:
                self._falhar(ctrl, "%s: valor inválido." % c.rotulo)
                return
            if c.obrigatorio and valor in (None, ""):
                self._falhar(ctrl, "Preencha: %s." % c.rotulo)
                return
            saida[c.chave] = valor
        self.resultado = saida
        self.EndModal(wx.ID_OK)

    def _falhar(self, ctrl, texto):
        self.erro.SetLabel(texto)
        self.Layout()
        if self.fala:
            self.fala.falar(texto, True)
        ctrl.SetFocus()
