"""Janela principal: as cinco abas do site.

Uma entrada só na barra de menus ("Menu"), como no Controle Financeiro. O
rótulo de cada campo e de cada lista nasce antes dele (ordem que o leitor de
tela segue). Nada de caixas que prendam o foco: avisos vão para a barra de
status e para a fala.
"""
import datetime
import functools
import logging
import os
import shutil
import sys
import threading

import wx

from contracheque import (__version__, ajuda, atualizacao, config, dialogos,
                          documentos, exportacao, formatos,
                          nuvem as nuvem_mod, preferencias, regras, resumos)
from contracheque.banco import MesConfirmado, agora_iso
from contracheque.fala import Fala
from contracheque.exportar_form import Exportacao
from contracheque.formulario import Campo, Formulario, rotulado
from contracheque.revisao import Revisao
from contracheque.revisao_tabela import RevisaoTabela
from contracheque import tabelas

log = logging.getLogger("contracheque.janela")

L = "contracheque_lancamentos_mes"
RUB = "contracheque_rubricas_catalogo"
SAL = "contracheque_salario_base"
PAR = "contracheque_parametros_calculo"
TAB = "contracheque_tabelas_oficiais"
DOC = "contracheque_documentos_oficiais"
ITE = "contracheque_itens_oficiais"
CONF = "contracheque_meses_confirmados"

INTERVALO_SYNC_MS = 5 * 60 * 1000
ESPERA_SYNC_MS = 2000
ESPERA_ATUALIZACAO_MS = 10 * 1000
ABAS = ("Lançamentos do mês", "Resumo", "Contracheque oficial",
        "Contracheques originais", "Configurações")


def seguro(funcao):
    """Erro num evento vai para o log e para a fala, sem derrubar o programa."""
    @functools.wraps(funcao)
    def envolvida(self, *args, **kwargs):
        try:
            return funcao(self, *args, **kwargs)
        except Exception:
            log.exception("erro em %s", funcao.__name__)
            self.avisar("Ocorreu um erro inesperado. Detalhes no log.", True)
    return envolvida


def cria_lista(painel, caixa, rotulo, colunas, altura=-1, proporcao=1):
    """Rótulo, depois a lista (nessa ordem de criação)."""
    texto = wx.StaticText(painel, label=rotulo)
    lista = wx.ListCtrl(painel, name=rotulo, style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
                        size=(-1, altura))
    for n, (titulo, largura, direita) in enumerate(colunas):
        lista.InsertColumn(n, titulo, width=largura,
                           format=wx.LIST_FORMAT_RIGHT if direita
                           else wx.LIST_FORMAT_LEFT)
    caixa.Add(texto, 0, wx.LEFT | wx.TOP, 8)
    caixa.Add(lista, proporcao, wx.EXPAND | wx.ALL, 8)
    return lista


def cria_leitura(painel, caixa, rotulo, altura=90, proporcao=0):
    """Texto somente leitura, navegável com as setas."""
    texto = wx.StaticText(painel, label=rotulo)
    area = wx.TextCtrl(painel, name=rotulo, size=(-1, altura),
                       style=wx.TE_MULTILINE | wx.TE_READONLY)
    caixa.Add(texto, 0, wx.LEFT | wx.TOP, 8)
    caixa.Add(area, proporcao, wx.EXPAND | wx.ALL, 8)
    return area


def preencher(lista, linhas):
    """Troca o conteúdo em bloco, mantendo a linha em foco quando possível."""
    anterior = lista.GetFirstSelected()
    lista.Freeze()
    try:
        lista.DeleteAllItems()
        for n, textos in enumerate(linhas):
            lista.InsertItem(n, textos[0])
            for col, t in enumerate(textos[1:], 1):
                lista.SetItem(n, col, t)
    finally:
        lista.Thaw()
    if linhas:
        n = min(max(anterior, 0), len(linhas) - 1)
        lista.Select(n)
        lista.Focus(n)


class Janela(wx.Frame):
    def __init__(self, banco, nuvem):
        super().__init__(None, title="Contracheque", size=(1000, 700))
        self.banco, self.nuvem = banco, nuvem
        if getattr(sys, "frozen", False):
            self.SetIcon(wx.Icon(sys.executable, wx.BITMAP_TYPE_ICO))
        self.fala = Fala()
        self.mes = formatos.mes_atual()
        self._lanc = []            # lançamentos na lista, na mesma ordem
        self._sincronizando = self._de_novo = False
        self._doc_ocupado = False  # envio, leitura ou download em andamento
        self._docs = []            # documentos na lista, na mesma ordem
        self._espera = None
        self._menu_aberto = False
        self._criar_menu()
        self.CreateStatusBar()
        painel = wx.Panel(self)
        self.abas = wx.Notebook(painel, name="Seções do Contracheque")
        self._pag_lanc = self._criar_lancamentos()
        self._pag_resumo = self._criar_resumo()
        self._pag_oficial = self._criar_oficial()
        self._pag_originais = self._criar_originais()
        self._pag_config = self._criar_config()
        for pagina, nome in zip((self._pag_lanc, self._pag_resumo,
                                 self._pag_oficial, self._pag_originais,
                                 self._pag_config), ABAS):
            self.abas.AddPage(pagina, nome)
        caixa = wx.BoxSizer(wx.VERTICAL)
        caixa.Add(self.abas, 1, wx.EXPAND)
        painel.SetSizer(caixa)
        self.abas.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self._ao_trocar_aba)
        self._relogio = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self.sincronizar(), self._relogio)
        self.Bind(wx.EVT_CLOSE, self._ao_fechar)
        self.recarregar()

    # ------------------------------------------------------------ menu
    def _item(self, menu, rotulo, acao):
        item = menu.Append(wx.ID_ANY, rotulo)
        self.Bind(wx.EVT_MENU, acao, item)
        return item

    def _criar_menu(self):
        principal = wx.Menu()
        ir = wx.Menu()
        for n, nome in enumerate(ABAS, 1):
            self._item(ir, "%s\tAlt+%d" % (nome, n),
                       lambda e, n=n - 1: self.ir_para(n))
        principal.AppendSubMenu(ir, "Ir para")
        lanc = wx.Menu()
        self._item(lanc, "Novo lançamento\tCtrl+N", self._novo_lancamento)
        self._item(lanc, "Editar lançamento\tCtrl+E", self._editar_lancamento)
        self._item(lanc, "Excluir lançamento", self._excluir_lancamento)
        self._item(lanc, "Mês anterior\tCtrl+PgUp", lambda e: self.mudar_mes(-1))
        self._item(lanc, "Próximo mês\tCtrl+PgDn", lambda e: self.mudar_mes(1))
        self._item(lanc, "Confirmar ou reabrir o mês\tCtrl+M",
                   self._alternar_confirmacao)
        principal.AppendSubMenu(lanc, "Lançamentos")
        sinc = wx.Menu()
        self._item(sinc, "Sincronizar agora\tF5", lambda e: self.sincronizar(True))
        self._item_entrar = self._item(sinc, "Entrar com o Google", self._entrar)
        self._item_desconectar = self._item(sinc, "Desconectar", self._desconectar)
        principal.AppendSubMenu(sinc, "Sincronização")
        menu_ajuda = wx.Menu()
        self._item(menu_ajuda, "Guia de uso	F1", self._guia)
        self._item(menu_ajuda, "Novidades", self._novidades)
        self._item(menu_ajuda, "Verificar atualizações", self._verificar_agora)
        self._item(menu_ajuda, "Sobre", self._sobre)
        principal.AppendSubMenu(menu_ajuda, "Ajuda")
        principal.AppendSeparator()
        self._item(principal, "Sair\tCtrl+Q", lambda e: self.Close())
        barra = wx.MenuBar()
        barra.Append(principal, "Menu")
        self.SetMenuBar(barra)
        self.Bind(wx.EVT_MENU_OPEN, self._ao_abrir_menu)
        self.Bind(wx.EVT_MENU_CLOSE, self._ao_fechar_menu)

    def _atualizar_menu_conta(self):
        """Logado: o item de entrar vira 'Conectado como ...' (desligado) e
        só então Desconectar vale; sem login, o contrário."""
        logado = bool(self.nuvem.sessao)
        self._item_entrar.SetItemLabel(
            "Conectado como %s" % self.nuvem.email if logado
            else "Entrar com o Google")
        self._item_entrar.Enable(not logado)
        self._item_desconectar.Enable(logado)

    def _ao_abrir_menu(self, evt):
        self._menu_aberto = True
        self._atualizar_menu_conta()
        evt.Skip()

    def _ao_fechar_menu(self, evt):
        self._menu_aberto = False
        evt.Skip()

    def ir_para(self, n):
        self.abas.SetSelection(n)
        self._foco_da_aba(n)

    def _foco_da_aba(self, n):
        alvo = (self.lista_lanc, self.texto_resumo, self.lista_oficial,
                self.lista_originais, self.escolha_secao)[n]
        alvo.SetFocus()

    @seguro
    def _ao_trocar_aba(self, evt):
        if evt.GetSelection() == 1:
            self._atualizar_resumo()
        evt.Skip()

    # ------------------------------------------------------------ avisos
    def avisar(self, texto, interromper=False):
        self.SetStatusText(texto)
        self.fala.falar(texto, interromper)

    # ------------------------------------------------------------ dados
    def _dados(self):
        b = self.banco
        return dict(rubricas=b.listar(RUB), salarios=b.listar(SAL),
                    parametros=b.listar(PAR), tabelas=b.listar(TAB))

    def recarregar(self):
        self.dados = self._dados()
        self._mostrar_lancamentos()
        self._atualizar_resumo()
        self._mostrar_documentos()
        self._mostrar_secao()

    # ------------------------------------------------------------ aba 1
    def _criar_lancamentos(self):
        p = wx.Panel(self.abas)
        caixa = wx.BoxSizer(wx.VERTICAL)
        linha = wx.BoxSizer(wx.HORIZONTAL)
        linha.Add(wx.StaticText(p, label="Mês (mm/aaaa)"), 0,
                  wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8)
        self.campo_mes = wx.TextCtrl(p, name="Mês (mm/aaaa)",
                                     value=formatos.texto_mes(self.mes),
                                     style=wx.TE_PROCESS_ENTER)
        linha.Add(self.campo_mes, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        for rotulo, acao in (("Mês &anterior", lambda e: self.mudar_mes(-1)),
                             ("&Próximo mês", lambda e: self.mudar_mes(1))):
            b = wx.Button(p, label=rotulo)
            b.Bind(wx.EVT_BUTTON, acao)
            linha.Add(b, 0, wx.LEFT, 8)
        caixa.Add(linha, 0, wx.TOP | wx.BOTTOM, 8)
        self.status_mes = wx.StaticText(p, label="")
        caixa.Add(self.status_mes, 0, wx.LEFT | wx.RIGHT, 8)
        botoes = wx.BoxSizer(wx.HORIZONTAL)
        self.botoes_lanc = {}
        for chave, rotulo, acao in (
                ("novo", "&Novo lançamento", self._novo_lancamento),
                ("editar", "&Editar", self._editar_lancamento),
                ("excluir", "E&xcluir", self._excluir_lancamento),
                ("confirmar", "&Confirmar conforme o oficial",
                 self._alternar_confirmacao)):
            b = wx.Button(p, label=rotulo)
            b.Bind(wx.EVT_BUTTON, acao)
            botoes.Add(b, 0, wx.RIGHT, 8)
            self.botoes_lanc[chave] = b
        caixa.Add(botoes, 0, wx.ALL, 8)
        self.lista_lanc = cria_lista(
            p, caixa, "Lançamentos registrados",
            (("Data", 90, False), ("Rubrica", 90, False),
             ("Descrição", 340, False), ("Qtd.", 70, True),
             ("Valor", 110, True)), proporcao=3)
        self.lista_lanc.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._editar_lancamento)
        self.lista_lanc.Bind(wx.EVT_KEY_DOWN, self._tecla_lancamentos)
        self.texto_recorrentes = cria_leitura(p, caixa, "Recorrentes do mês",
                                              proporcao=1)
        self.texto_itens_oficiais = cria_leitura(
            p, caixa, "Itens do contracheque oficial (este mês)", proporcao=1)
        self.campo_mes.Bind(wx.EVT_TEXT_ENTER, self._ir_ao_mes)
        self.campo_mes.Bind(wx.EVT_KILL_FOCUS, self._ir_ao_mes)
        p.SetSizer(caixa)
        return p

    def _tecla_lancamentos(self, evt):
        if evt.GetKeyCode() == wx.WXK_DELETE and evt.GetModifiers() == 0:
            self._excluir_lancamento(None)
        else:
            evt.Skip()

    @seguro
    def _ir_ao_mes(self, evt):
        evt.Skip()
        try:
            novo = formatos.ler_mes(self.campo_mes.GetValue())
        except ValueError:
            self.avisar("Mês inválido. Digite assim: 11/2026.", True)
            return
        if novo and novo != self.mes:
            self.mes = novo
            self._mostrar_lancamentos()
            self._atualizar_resumo()
            self.avisar(self._texto_estado_mes(), True)

    def mudar_mes(self, passo):
        self.mes = formatos.somar_meses(self.mes, passo)
        self.campo_mes.ChangeValue(formatos.texto_mes(self.mes))
        self._mostrar_lancamentos()
        self._atualizar_resumo()
        self.avisar("%s. %s" % (formatos.mes_por_extenso(self.mes),
                                self._texto_estado_mes()), True)

    def _confirmacao(self):
        achadas = self.banco.listar(CONF, mes_referencia=self.mes)
        return achadas[0] if achadas else None

    def _texto_estado_mes(self):
        c = self._confirmacao()
        if c:
            return ("Mês confirmado em %s, conferido contra o contracheque "
                    "oficial. Lançamentos somente leitura."
                    % formatos.texto_data((c.get("confirmado_em") or "")[:10]))
        return ("Mês em aberto: você pode lançar itens livremente até "
                "confirmar contra o contracheque oficial.")

    def _mostrar_lancamentos(self):
        lancs = sorted(self.banco.listar(L, mes_referencia=self.mes),
                       key=lambda l: (l.get("data_evento") or "",
                                      l.get("created_at") or ""))
        self._lanc = lancs
        rubricas = {r["codigo"]: r for r in self.dados["rubricas"]}
        linhas = []
        for l in lancs:
            cod = l.get("rubrica_codigo")
            linhas.append([
                formatos.texto_data(l.get("data_evento")) or "—",
                cod or "—", l["descricao"] or "",
                formatos.texto_numero(l.get("quantidade")).rstrip("0").rstrip(",")
                if l.get("quantidade") is not None else "",
                regras.formatar_moeda(l["valor_calculado"])
                if l.get("valor_calculado") is not None else ""])
        preencher(self.lista_lanc, linhas)
        confirmado = self._confirmacao() is not None
        self.status_mes.SetLabel("%s — %s" % (
            formatos.mes_por_extenso(self.mes), self._texto_estado_mes()))
        for chave in ("novo", "editar", "excluir"):
            self.botoes_lanc[chave].Enable(not confirmado)
        self.botoes_lanc["confirmar"].SetLabel(
            "&Reabrir mês para edição" if confirmado
            else "&Confirmar conforme o oficial")
        self.texto_recorrentes.SetValue(
            resumos.texto_recorrentes(lancs, self.dados["rubricas"]))
        docs = self.banco.listar(DOC, mes_referencia=self.mes)
        self.texto_itens_oficiais.SetValue(
            resumos.texto_itens_oficiais(docs, self.banco.listar(ITE)))
        self.Layout()

    def _lancamento_atual(self):
        n = self.lista_lanc.GetFirstSelected()
        return self._lanc[n] if 0 <= n < len(self._lanc) else None

    def _campos_lancamento(self, l=None):
        l = l or {}
        rubs = [("", "Sem rubrica específica")] + [
            (r["codigo"], "%s — %s" % (r["codigo"], r["descricao"]))
            for r in self.dados["rubricas"]]
        return [
            Campo("mes_referencia", "Mês de referência (mm/aaaa)", "mes",
                  l.get("mes_referencia") or self.mes, obrigatorio=True),
            Campo("rubrica_codigo", "Rubrica", "escolha",
                  l.get("rubrica_codigo") or "", rubs),
            Campo("data_evento", "Data do evento (opcional, dd/mm/aaaa)", "data",
                  l.get("data_evento")),
            Campo("descricao", "Descrição", "texto", l.get("descricao"),
                  obrigatorio=False),
            Campo("quantidade", "Quantidade (opcional; horas ou dias)",
                  "numero", l.get("quantidade")),
            Campo("valor_calculado",
                  "Valor calculado (opcional; vazio calcula pela rubrica)",
                  "numero", l.get("valor_calculado")),
            Campo("observacoes", "Observações", "longo", l.get("observacoes"))]

    @seguro
    def _novo_lancamento(self, _evt=None):
        self._formulario_lancamento(None)

    @seguro
    def _editar_lancamento(self, _evt=None):
        l = self._lancamento_atual()
        if l is None:
            self.avisar("Nenhum lançamento selecionado.", True)
            return
        self._formulario_lancamento(l)

    def _formulario_lancamento(self, l):
        if self._confirmacao():
            self.avisar("Este mês está confirmado e somente leitura. Reabra "
                        "o mês para editar.", True)
            return
        dlg = Formulario(self, "Editar lançamento" if l else "Novo lançamento",
                         self._campos_lancamento(l), self.fala)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            self.lista_lanc.SetFocus()
            return
        v = dlg.resultado
        dlg.Destroy()
        rub = next((r for r in self.dados["rubricas"]
                    if r["codigo"] == v["rubrica_codigo"]), None)
        descricao = v["descricao"] or (rub["descricao"] if rub else None)
        if not descricao:
            self.avisar("Informe a descrição.", True)
            self._formulario_lancamento(dict(l or {}, **v))
            return
        quantidade = v["quantidade"]
        if (quantidade is None and rub
                and rub is regras.rubrica_dias_trabalhados(self.dados["rubricas"])):
            # Dias trabalhados sem quantidade: dias do mês − atestados − férias
            outros = [x for x in self._lanc
                      if x["mes_referencia"] == v["mes_referencia"]
                      and x["id"] != (l or {}).get("id")]
            quantidade = regras.dias_trabalhados(
                outros, self.dados["rubricas"], self.dados["parametros"],
                v["mes_referencia"])
        if quantidade is None and rub and rub.get("lancamento_recorrente"):
            quantidade = 1.0
        valor = v["valor_calculado"]
        sem_valor = False
        if valor is None and rub:
            sal = resumos.salario_atual(self.dados["salarios"])
            calculado = regras.valor_evento_recorrente(
                rub, quantidade, float(sal["valor"]) if sal else None,
                self.dados["parametros"])
            if calculado is not None:
                valor = regras.arredondar(calculado)
            elif rub.get("unidade_calculo") == "valor_fixo_evento":
                sem_valor = True
        dados = dict(
            mes_referencia=v["mes_referencia"], rubrica_codigo=v["rubrica_codigo"]
            or None, data_evento=v["data_evento"], descricao=descricao,
            quantidade=quantidade, valor_calculado=valor,
            observacoes=v["observacoes"])
        if l:
            dados["id"] = l["id"]
        try:
            salvo = self.banco.salvar(L, dados)
        except MesConfirmado:
            self.avisar("Esse mês já foi confirmado contra o contracheque "
                        "oficial e está somente leitura.", True)
            return
        self.mes = salvo["mes_referencia"]
        self.campo_mes.ChangeValue(formatos.texto_mes(self.mes))
        self.recarregar()
        recalculou = (self._mexe_em_dias(v["rubrica_codigo"],
                                         (l or {}).get("rubrica_codigo"))
                      and self._sincronizar_dias_trabalhados(self.mes))
        for n, x in enumerate(self._lanc):
            if x["id"] == salvo["id"]:
                self.lista_lanc.Select(n)
                self.lista_lanc.Focus(n)
        self.lista_lanc.SetFocus()
        self.avisar("Lançamento %s.%s" % (
            "salvo" if l else "adicionado",
            (' Cadastre o "valor por evento" em Configurações para calcular o '
             "valor automaticamente." if sem_valor else "")
            + (" Dias trabalhados recalculados." if recalculou else "")), True)
        self.agendar_sincronizacao()

    def _mexe_em_dias(self, *codigos):
        """Algum dos códigos é de atestado ou férias (muda os dias trabalhados)?"""
        por_codigo = {r["codigo"]: r for r in self.dados["rubricas"]}
        return any((por_codigo.get(c) or {}).get("categoria")
                   in regras.CATEGORIAS_AUSENCIA for c in codigos if c)

    def _sincronizar_dias_trabalhados(self, mes):
        """Recalcula o lançamento de dias trabalhados do mês (30 − atestados
        − férias, valor = salário ÷ 30 × dias). Devolve True se mudou algo."""
        sal = resumos.salario_atual(self.dados["salarios"])
        ajuste = regras.ajuste_dias_trabalhados(
            mes, self.banco.listar(L, mes_referencia=mes), self.dados["rubricas"],
            self.dados["parametros"], float(sal["valor"]) if sal else None)
        if ajuste is None:
            return False
        try:
            self.banco.salvar(L, ajuste)
        except MesConfirmado:
            return False
        self.recarregar()
        return True

    @seguro
    def _excluir_lancamento(self, _evt=None):
        l = self._lancamento_atual()
        if l is None:
            self.avisar("Nenhum lançamento selecionado.", True)
            return
        if self._confirmacao():
            self.avisar("Mês confirmado: somente leitura.", True)
            return
        if wx.MessageBox("Excluir este lançamento?\n\n%s" % l["descricao"],
                         "Excluir lançamento", wx.YES_NO | wx.NO_DEFAULT
                         | wx.ICON_QUESTION, self) != wx.YES:
            self.lista_lanc.SetFocus()
            return
        self.banco.excluir(L, l["id"])
        self.recarregar()
        recalculou = (self._mexe_em_dias(l.get("rubrica_codigo"))
                      and self._sincronizar_dias_trabalhados(l["mes_referencia"]))
        self.lista_lanc.SetFocus()
        self.avisar("Lançamento excluído.%s" % (
            " Dias trabalhados recalculados." if recalculou else ""), True)
        self.agendar_sincronizacao()

    @seguro
    def _alternar_confirmacao(self, _evt=None):
        c = self._confirmacao()
        extenso = formatos.mes_por_extenso(self.mes)
        if c:
            pergunta, aviso = "Reabrir %s para edição?" % extenso, "Mês reaberto."
        else:
            pergunta = ("Confirmar %s como conforme o contracheque oficial? Os "
                        "lançamentos desse mês ficarão somente leitura." % extenso)
            aviso = "Mês confirmado."
        if wx.MessageBox(pergunta, "Confirmação do mês",
                         wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES:
            return
        if c:
            self.banco.excluir(CONF, c["id"])
        else:
            self.banco.salvar(CONF, dict(mes_referencia=self.mes,
                                         confirmado_em=agora_iso()))
        self.recarregar()
        self.botoes_lanc["confirmar"].SetFocus()
        self.avisar(aviso, True)
        self.agendar_sincronizacao()

    # ------------------------------------------------------------ aba 2
    def _criar_resumo(self):
        p = wx.Panel(self.abas)
        caixa = wx.BoxSizer(wx.VERTICAL)
        self.texto_resumo = cria_leitura(p, caixa, "Resumo do mês", 300, 1)
        p.SetSizer(caixa)
        return p

    def _atualizar_resumo(self):
        self.texto_resumo.SetValue(resumos.texto_do_mes(
            self.mes, self.banco.listar(L, mes_referencia=self.mes),
            self.dados["rubricas"], self.dados["salarios"],
            self.dados["tabelas"], self.dados["parametros"]))

    # ------------------------------------------------------------ aba 3
    def _criar_oficial(self):
        p = wx.Panel(self.abas)
        caixa = wx.BoxSizer(wx.VERTICAL)
        self.lista_oficial = cria_lista(
            p, caixa, "Documentos oficiais enviados",
            (("Mês", 80, False), ("Arquivo", 300, False),
             ("Situação", 150, False), ("Líquido", 110, True)))
        self.botoes_oficial = self._botoes(p, caixa, (
            ("enviar", "&Enviar PDF…", self._enviar_pdf),
            ("revisar", "&Revisar itens", self._revisar_documento),
            ("ler", "&Ler com IA de novo", self._reler_documento),
            ("exportar", "Exportar para o &Financeiro",
             self._exportar_documento),
            ("excluir", "E&xcluir", self._excluir_documento)))
        self.lista_oficial.Bind(wx.EVT_LIST_ITEM_ACTIVATED,
                                self._revisar_documento)
        self.lista_oficial.Bind(wx.EVT_KEY_DOWN, self._tecla_documento)
        p.SetSizer(caixa)
        return p

    @staticmethod
    def _botoes(painel, caixa, definicao):
        linha = wx.BoxSizer(wx.HORIZONTAL)
        botoes = {}
        for chave, rotulo, acao in definicao:
            b = wx.Button(painel, label=rotulo)
            b.Bind(wx.EVT_BUTTON, acao)
            linha.Add(b, 0, wx.RIGHT, 8)
            botoes[chave] = b
        caixa.Add(linha, 0, wx.ALL, 8)
        return botoes

    # ------------------------------------------------------------ aba 4
    def _criar_originais(self):
        p = wx.Panel(self.abas)
        caixa = wx.BoxSizer(wx.VERTICAL)
        self.lista_originais = cria_lista(
            p, caixa, "Contracheques originais",
            (("Mês", 80, False), ("Arquivo", 300, False),
             ("Pagamento", 100, False), ("Empregador", 200, False),
             ("Líquido", 110, True)))
        self.botoes_originais = self._botoes(p, caixa, (
            ("abrir", "&Abrir", self._abrir_original),
            ("salvar", "&Salvar cópia…", self._salvar_original)))
        self.lista_originais.Bind(wx.EVT_LIST_ITEM_ACTIVATED,
                                  self._abrir_original)
        p.SetSizer(caixa)
        return p

    def _mostrar_documentos(self):
        self._docs = sorted(self.banco.listar(DOC),
                            key=lambda d: d["mes_referencia"], reverse=True)
        docs = self._docs
        liq = lambda d: (regras.formatar_moeda(d["pagamento_liquido"])
                         if d.get("pagamento_liquido") is not None else "")
        preencher(self.lista_oficial, [
            [formatos.texto_mes(d["mes_referencia"]), d["nome_arquivo"] or "",
             documentos.SITUACOES.get(d.get("status_extracao"),
                                      d.get("status_extracao") or "")
             + (", exportado" if d.get("financeiro_lancamento_id") else ""),
             liq(d)] for d in docs])
        preencher(self.lista_originais, [
            [formatos.texto_mes(d["mes_referencia"]), d["nome_arquivo"] or "",
             formatos.texto_data(d.get("data_pagamento")),
             d.get("nome_empregador") or "", liq(d)] for d in docs])

    # ------------------------------------------------------------ aba 5
    def _secoes(self):
        return [
            dict(nome="Salário-base", colunas=(("Vigente desde", 120, False),
                                               ("Valor", 120, True),
                                               ("Observação", 300, False)),
                 tabela=SAL, linhas=self._linhas_salario, novo=self._novo_salario,
                 editar=None, excluir=None),
            dict(nome="Valores por evento", colunas=(
                ("Rubrica", 300, False), ("Valor atual", 120, True)),
                 tabela=None, linhas=self._linhas_eventos,
                 novo=self._novo_valor_evento, editar=None, excluir=None),
            dict(nome="Parâmetros de cálculo", colunas=(
                ("Identificador", 220, False), ("Descrição", 260, False),
                ("Valor", 110, True), ("Vigente desde", 110, False)),
                 tabela=PAR, linhas=self._linhas_parametros,
                 novo=self._novo_parametro, editar=None, excluir=None),
            dict(nome="Rubricas", colunas=(
                ("Código", 90, False), ("Descrição", 260, False),
                ("Tipo", 80, False), ("Categoria", 180, False),
                ("Recorrente", 150, False)),
                 tabela=RUB, linhas=self._linhas_rubricas,
                 novo=lambda: self._form_rubrica(None),
                 editar=self._form_rubrica, excluir=True),
            dict(nome="Categorias no Financeiro", colunas=(
                ("Categoria do contracheque", 260, False),
                ("Categoria no Financeiro", 240, False)),
                 tabela=None, linhas=self._linhas_mapa,
                 novo=None, editar=None, excluir=None,
                 editar_chave=self._editar_mapa),
            dict(nome="Tabelas oficiais (INSS e IRRF)", colunas=(
                ("Tabela", 70, False), ("Vigente desde", 110, False),
                ("Faixa", 50, True), ("De", 100, True), ("Até", 100, True),
                ("Alíquota", 70, True), ("Parcela a deduzir", 110, True)),
                 tabela=TAB, linhas=self._linhas_tabelas,
                 novo=self._nova_faixa, editar=None, excluir=True)]

    def _criar_config(self):
        p = wx.Panel(self.abas)
        caixa = wx.BoxSizer(wx.VERTICAL)
        self._secs = self._secoes()
        self.escolha_secao = rotulado(p, caixa, "Seção", lambda: wx.Choice(
            p, choices=[s["nome"] for s in self._secs]))
        self.escolha_secao.SetSelection(0)
        self.escolha_secao.Bind(wx.EVT_CHOICE, lambda e: self._mostrar_secao(True))
        self.lista_config = cria_lista(p, caixa, "Itens da seção",
                                       self._secs[0]["colunas"], proporcao=1)
        botoes = wx.BoxSizer(wx.HORIZONTAL)
        self.botoes_config = {}
        for chave, rotulo, acao in (("novo", "&Novo", self._config_novo),
                                    ("editar", "&Editar", self._config_editar),
                                    ("excluir", "E&xcluir", self._config_excluir)):
            b = wx.Button(p, label=rotulo)
            b.Bind(wx.EVT_BUTTON, acao)
            botoes.Add(b, 0, wx.RIGHT, 8)
            self.botoes_config[chave] = b
        for chave, rotulo, acao in (
                ("tabela_ia", "Buscar &tabela oficial com IA…", self._buscar_tabela),
                ("minimo_ia", "Buscar salário &mínimo com IA…",
                 self._buscar_minimo)):
            b = wx.Button(p, label=rotulo)
            b.Bind(wx.EVT_BUTTON, acao)
            botoes.Add(b, 0, wx.RIGHT, 8)
            self.botoes_config[chave] = b
        caixa.Add(botoes, 0, wx.ALL, 8)
        self.lista_config.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._config_editar)
        p.SetSizer(caixa)
        self._linhas_config = []
        return p

    def _secao(self):
        return self._secs[self.escolha_secao.GetSelection()]

    def _mostrar_secao(self, trocou=False):
        s = self._secao()
        if trocou or self.lista_config.GetColumnCount() != len(s["colunas"]):
            self.lista_config.DeleteAllColumns()
            for n, (titulo, largura, direita) in enumerate(s["colunas"]):
                self.lista_config.InsertColumn(
                    n, titulo, width=largura,
                    format=wx.LIST_FORMAT_RIGHT if direita else wx.LIST_FORMAT_LEFT)
        self._linhas_config = s["linhas"]()
        preencher(self.lista_config, [t for _, t in self._linhas_config])
        self.botoes_config["novo"].Enable(s["novo"] is not None)
        self.botoes_config["editar"].Enable(
            s["editar"] is not None or bool(s.get("editar_chave")))
        self.botoes_config["excluir"].Enable(bool(s["excluir"]))
        if trocou:
            self.avisar("%s: %d iten%s." % (
                s["nome"], len(self._linhas_config),
                "" if len(self._linhas_config) == 1 else "s"), True)

    def _linha_config(self):
        n = self.lista_config.GetFirstSelected()
        return self._linhas_config[n][0] if 0 <= n < len(self._linhas_config) \
            else None

    def _linhas_salario(self):
        return [(s["id"], [formatos.texto_data(s["vigencia_inicio"]),
                           regras.formatar_moeda(s["valor"]),
                           s.get("observacao") or ""])
                for s in sorted(self.dados["salarios"],
                                key=lambda s: s["vigencia_inicio"], reverse=True)]

    def _linhas_eventos(self):
        saida = []
        for r in self.dados["rubricas"]:
            if r.get("lancamento_recorrente") and \
                    r.get("unidade_calculo") == "valor_fixo_evento":
                atual = regras.valor_parametro(
                    self.dados["parametros"], "valor_evento_" + r["codigo"], None)
                saida.append((r["codigo"], [
                    "%s (%s)" % (r["descricao"], r["codigo"]),
                    regras.formatar_moeda(atual) if atual is not None
                    else "ainda não definido"]))
        return saida

    def _linhas_parametros(self):
        return [(p["id"], [p["chave"], p.get("descricao") or "",
                           ("%s%%" % formatos.texto_numero(p["valor"]))
                           if p.get("tipo_valor") == "percentual"
                           else regras.formatar_moeda(p["valor"]),
                           formatos.texto_data(p["vigencia_inicio"])])
                for p in self.dados["parametros"]]

    def _linhas_rubricas(self):
        categorias = dict(resumos.ROTULOS_CATEGORIA)
        return [(r["id"], [
            r["codigo"], r["descricao"],
            "Provento" if r["tipo"] == "provento" else "Desconto",
            categorias.get(r.get("categoria"), r.get("categoria") or ""),
            resumos.ROTULO_UNIDADE.get(r.get("unidade_calculo"), "Sim")
            if r.get("lancamento_recorrente") else "—"])
            for r in self.dados["rubricas"]]

    def _linhas_tabelas(self):
        faixas = sorted(self.dados["tabelas"], key=lambda t: (
            t["tipo"], tuple(-ord(c) for c in t["vigencia_inicio"]),
            t["faixa_ordem"]))
        num = lambda v: formatos.texto_numero(v) if v is not None else "—"
        return [(t["id"], [t["tipo"], formatos.texto_data(t["vigencia_inicio"]),
                           str(int(t["faixa_ordem"])), num(t["valor_de"]),
                           num(t["valor_ate"]), num(t["aliquota"]) + "%",
                           num(t["parcela_deduzir"])]) for t in faixas]

    def _linhas_mapa(self):
        mapa = exportacao.mapa_categorias(self.banco)
        return [(chave, [rotulo, mapa.get(chave) or "—"])
                for chave, rotulo in resumos.ROTULOS_CATEGORIA]

    def _editar_mapa(self, chave):
        atual = exportacao.mapa_categorias(self.banco).get(chave, "")
        v = self._formulario(
            "Categoria no Financeiro", [Campo(
                "categoria", "Categoria no Financeiro (vazio para limpar)",
                valor=atual)])
        if v is None:
            return
        nome = v["categoria"] or ""
        existente = next((m for m in self.banco.listar(exportacao.MAPA)
                          if m["categoria_contracheque"] == chave), None)
        if not nome:
            if existente:
                self.banco.excluir(exportacao.MAPA, existente["id"])
        else:
            self.banco.salvar(exportacao.MAPA, dict(
                existente or {}, categoria_contracheque=chave,
                categoria_financeiro=nome))
        self._pos_config("Categoria salva." if nome else "Categoria limpa.")

    @seguro
    def _config_novo(self, _evt=None):
        self._secao()["novo"]()

    @seguro
    def _config_editar(self, _evt=None):
        s = self._secao()
        chave = self._linha_config()
        if chave is None:
            return
        if s.get("editar_chave"):
            s["editar_chave"](chave)
        elif s["editar"] is not None:
            s["editar"](self.banco.obter(s["tabela"], chave))

    @seguro
    def _config_excluir(self, _evt=None):
        s = self._secao()
        chave = self._linha_config()
        if not s["excluir"] or chave is None:
            self.avisar("Nenhum item selecionado.", True)
            return
        if wx.MessageBox("Excluir este item do catálogo?", "Excluir",
                         wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
                         self) != wx.YES:
            return
        self.banco.excluir(s["tabela"], chave)
        self.recarregar()
        self.lista_config.SetFocus()
        self.avisar("Item excluído.", True)
        self.agendar_sincronizacao()

    def _pos_config(self, aviso):
        self.recarregar()
        self.lista_config.SetFocus()
        self.avisar(aviso, True)
        self.agendar_sincronizacao()

    def _formulario(self, titulo, campos):
        dlg = Formulario(self, titulo, campos, self.fala)
        ok = dlg.ShowModal() == wx.ID_OK
        resultado = dlg.resultado
        dlg.Destroy()
        if not ok:
            self.lista_config.SetFocus()
            return None
        return resultado

    def _novo_salario(self):
        v = self._formulario("Novo salário-base", [
            Campo("valor", "Novo valor (R$)", "numero", obrigatorio=True),
            Campo("vigencia_inicio", "Vigente a partir de (dd/mm/aaaa)", "data",
                  datetime.date.today().isoformat(), obrigatorio=True)])
        if v:
            self.banco.salvar(SAL, dict(v, observacao="Atualizado manualmente"))
            self._pos_config("Salário-base atualizado.")

    def _novo_valor_evento(self):
        eventos = [(r["codigo"], "%s (%s)" % (r["descricao"], r["codigo"]))
                   for r in self.dados["rubricas"]
                   if r.get("lancamento_recorrente")
                   and r.get("unidade_calculo") == "valor_fixo_evento"]
        if not eventos:
            self.avisar("Nenhuma rubrica recorrente com valor fixo por evento.",
                        True)
            return
        v = self._formulario("Valor por evento", [
            Campo("codigo", "Rubrica", "escolha", eventos[0][0], eventos),
            Campo("valor", "Novo valor por evento (R$)", "numero",
                  obrigatorio=True)])
        if v:
            rub = next(r for r in self.dados["rubricas"]
                       if r["codigo"] == v["codigo"])
            self.banco.salvar(PAR, dict(
                chave="valor_evento_" + v["codigo"],
                descricao="Valor por evento — " + rub["descricao"],
                tipo_valor="fixo", valor=v["valor"],
                vigencia_inicio=datetime.date.today().isoformat()))
            self._pos_config("Valor por evento salvo.")

    def _novo_parametro(self):
        v = self._formulario("Novo parâmetro", [
            Campo("chave", "Identificador", obrigatorio=True),
            Campo("descricao", "Descrição"),
            Campo("tipo_valor", "Tipo", "escolha", "percentual",
                  (("percentual", "Percentual"), ("fixo", "Valor fixo"))),
            Campo("valor", "Valor", "numero", obrigatorio=True)])
        if v:
            self.banco.salvar(PAR, dict(
                v, descricao=v["descricao"] or "",
                vigencia_inicio=datetime.date.today().isoformat()))
            self._pos_config("Parâmetro salvo.")

    def _form_rubrica(self, r):
        r = r or {}
        v = self._formulario("Editar rubrica" if r else "Nova rubrica", [
            Campo("codigo", "Código", valor=r.get("codigo"), obrigatorio=True),
            Campo("descricao", "Descrição", valor=r.get("descricao"),
                  obrigatorio=True),
            Campo("tipo", "Tipo", "escolha", r.get("tipo") or "provento",
                  (("provento", "Provento"), ("desconto", "Desconto"))),
            Campo("categoria", "Categoria genérica", "escolha",
                  r.get("categoria") or "salario_base", resumos.ROTULOS_CATEGORIA),
            Campo("lancamento_recorrente",
                  "Lançamento recorrente diário (ex.: refeição, falta, atraso, "
                  "atestado)", "marca", r.get("lancamento_recorrente")),
            Campo("unidade_calculo", "Como calcular o valor de cada evento "
                  "(só vale se for recorrente)", "escolha",
                  r.get("unidade_calculo") or "valor_fixo_evento",
                  resumos.UNIDADES)])
        if v:
            if not v["lancamento_recorrente"]:
                v["unidade_calculo"] = None
            dados = dict(v, origem=r.get("origem") or "manual", ativo=True)
            if r:
                dados["id"] = r["id"]
            self.banco.salvar(RUB, dados)
            self._pos_config("Rubrica salva.")

    # ---- tabelas oficiais e salário mínimo ----
    def _nova_faixa(self):
        hoje = datetime.date.today().isoformat()
        v = self._formulario("Nova faixa de tabela oficial", [
            Campo("tipo", "Tabela", "escolha", "INSS", tabelas.TIPOS),
            Campo("vigencia_inicio", "Vigente desde (dd/mm/aaaa)", "data", hoje,
                  obrigatorio=True),
            Campo("faixa_ordem", "Ordem da faixa", "numero", obrigatorio=True),
            Campo("valor_de", "Valor inicial (de)", "numero", obrigatorio=True),
            Campo("valor_ate", "Valor final (até; vazio = sem teto)", "numero"),
            Campo("aliquota", "Alíquota (%)", "numero", obrigatorio=True),
            Campo("parcela_deduzir", "Parcela a deduzir", "numero", 0.0),
            Campo("fonte", "Fonte")])
        if v:
            v["faixa_ordem"] = int(v["faixa_ordem"])
            v["parcela_deduzir"] = v["parcela_deduzir"] or 0.0
            self.banco.salvar(TAB, v)
            self._pos_config("Faixa salva.")

    @seguro
    def _buscar_tabela(self, _evt=None):
        if not self._exigir_conta():
            return
        v = self._formulario("Buscar tabela oficial com IA", [
            Campo("tipo", "Tabela", "escolha", "INSS", tabelas.TIPOS),
            Campo("mes", "Mês de referência (mm/aaaa)", "mes", self.mes,
                  obrigatorio=True)])
        if not v:
            return
        comp = tabelas.competencia(v["mes"])
        self._tarefa_doc(
            "Consultando fontes oficiais na web. Pode levar alguns segundos…",
            lambda: self.nuvem.buscar_tabela_oficial(v["tipo"], comp),
            lambda r: self._revisar_tabela(v["tipo"], r))

    def _revisar_tabela(self, tipo, resultado):
        tipo = resultado.get("tipo") if resultado.get("tipo") in dict(
            tabelas.TIPOS) else tipo
        fonte = resultado.get("fonte")
        aviso = ("Fonte indicada pela IA: %s. Confira antes de confirmar." % fonte
                 if fonte else "A IA não indicou uma fonte: confira os valores "
                 "com atenção antes de confirmar.")
        dlg = RevisaoTabela(self, tipo, resultado.get("vigencia_inicio"),
                            tabelas.faixas_da_busca(resultado), aviso, self.fala)
        try:
            ok = dlg.ShowModal() == wx.ID_OK
            r, faixas = dlg.resultado, dlg.faixas
        finally:
            dlg.Destroy()
        if not ok:
            self.avisar("Busca cancelada. Nada foi salvo.", True)
            return
        try:
            n = tabelas.salvar_tabela(self.banco, r["tipo"], r["vigencia_inicio"],
                                      faixas, fonte)
        except tabelas.ErroTabela as e:
            self.avisar(str(e), True)
            return
        self._pos_config("Tabela %s salva, com %d faixa%s." % (
            r["tipo"], n, "" if n == 1 else "s"))

    @seguro
    def _buscar_minimo(self, _evt=None):
        if not self._exigir_conta():
            return
        v = self._formulario("Buscar salário mínimo com IA", [
            Campo("mes", "Mês de referência (mm/aaaa)", "mes", self.mes,
                  obrigatorio=True)])
        if not v:
            return
        comp = tabelas.competencia(v["mes"])
        self._tarefa_doc(
            "Consultando fontes oficiais na web. Pode levar alguns segundos…",
            lambda: self.nuvem.buscar_salario_minimo(comp),
            self._revisar_minimo)

    def _revisar_minimo(self, resultado):
        dlg = Formulario(
            self, "Revisar salário mínimo", [
                Campo("valor", "Valor (R$)", "numero", resultado.get("valor"),
                      obrigatorio=True),
                Campo("vigencia_inicio", "Vigente desde (dd/mm/aaaa)", "data",
                      resultado.get("vigencia_inicio"), obrigatorio=True)],
            self.fala, "Fonte: %s. Revise antes de confirmar."
            % (resultado.get("fonte") or "não informada"),
            rotulo_ok="&Confirmar e salvar")
        try:
            ok = dlg.ShowModal() == wx.ID_OK
            r = dlg.resultado
        finally:
            dlg.Destroy()
        if not ok:
            self.avisar("Busca cancelada. Nada foi salvo.", True)
            return
        tabelas.salvar_salario_minimo(self.banco, r["valor"], r["vigencia_inicio"])
        self._pos_config("Salário mínimo atualizado.")

    # ------------------------------------------------------------ documentos
    def _doc_selecionado(self, lista):
        n = lista.GetFirstSelected()
        doc = self._docs[n] if 0 <= n < len(self._docs) else None
        if doc is None:
            self.avisar("Nenhum documento selecionado.", True)
        return doc

    def _tecla_documento(self, evt):
        if evt.GetKeyCode() == wx.WXK_DELETE:
            self._excluir_documento()
        else:
            evt.Skip()

    def _tarefa_doc(self, texto, trabalho, ao_terminar):
        """Uma operação de documento por vez, fora da thread da janela."""
        if self._doc_ocupado:
            self.avisar("Aguarde: há outra operação de documento em andamento.",
                        True)
            return
        self._doc_ocupado = True
        for b in (*self.botoes_oficial.values(), *self.botoes_originais.values()):
            b.Enable(False)
        self.avisar(texto, True)

        def terminou(resultado, erro):
            self._doc_ocupado = False
            for b in (*self.botoes_oficial.values(),
                      *self.botoes_originais.values()):
                b.Enable(True)
            if erro is not None:
                self._erro_documento(erro)
            else:
                self._guardar_erros(ao_terminar, resultado)
        self._em_segundo_plano(trabalho, terminou)

    @seguro
    def _guardar_erros(self, funcao, resultado):
        funcao(resultado)

    def _erro_documento(self, erro):
        if isinstance(erro, nuvem_mod.SemConexao):
            texto = "Sem conexão. Tente de novo quando a internet voltar."
        elif isinstance(erro, nuvem_mod.SessaoExpirada):
            self.nuvem.sair()
            texto = ("A sessão expirou. Use Menu, Sincronização, Entrar com o "
                     "Google.")
        elif isinstance(erro, nuvem_mod.AcessoNegado):
            texto = str(erro) or "Sua conta não pode enviar documentos."
        elif isinstance(erro, nuvem_mod.ErroLeituraIA):
            texto = "Não foi possível buscar: %s" % erro
        elif isinstance(erro, (documentos.ErroDocumento,
                               exportacao.ErroExportacao,
                               tabelas.ErroTabela)):
            texto = str(erro)
        elif isinstance(erro, OSError):
            texto = "Não foi possível ler ou gravar o arquivo: %s" % erro
        else:
            log.warning("documento: %r", erro, exc_info=erro)
            texto = "Erro: %s" % erro
        self.avisar(texto, True)

    def _exigir_conta(self):
        if self.nuvem.sessao:
            return True
        self.avisar("Entre com o Google (Menu, Sincronização) para usar esta "
                    "função.", True)
        return False

    def _escolher_pdf(self):
        dlg = wx.FileDialog(self, "Escolha o contracheque em PDF",
                            wildcard="PDF (*.pdf)|*.pdf",
                            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        try:
            return dlg.GetPath() if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()

    def _escolher_destino(self, nome):
        dlg = wx.FileDialog(self, "Salvar cópia do contracheque", defaultFile=nome,
                            wildcard="PDF (*.pdf)|*.pdf",
                            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        try:
            return dlg.GetPath() if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()

    @seguro
    def _enviar_pdf(self, _evt=None):
        if not self._exigir_conta():
            return
        caminho = self._escolher_pdf()
        if not caminho:
            self.lista_oficial.SetFocus()
            return
        mes = self.mes
        self._tarefa_doc(
            "Enviando e lendo o contracheque. Pode levar alguns segundos…",
            lambda: documentos.enviar_e_ler(self.banco, self.nuvem, caminho, mes),
            self._depois_da_leitura)

    def _depois_da_leitura(self, r):
        self.recarregar()
        self.agendar_sincronizacao()
        if r["erro"]:
            self.avisar(
                "O documento foi enviado, mas a leitura por IA falhou: %s. "
                "Selecione-o na lista e use Ler com IA de novo, ou Revisar "
                "itens para preencher à mão." % r["erro"], True)
            self.lista_oficial.SetFocus()
            return
        provedor = documentos.PROVEDORES.get(r["leitura"].get("_provedor"), "IA")
        self._abrir_revisao(
            r["doc"], documentos.cabecalho_da_leitura(r["leitura"], r["doc"]),
            documentos.itens_da_leitura(r["leitura"]),
            "Lido automaticamente (%s). Confira cada linha antes de salvar: "
            "a IA pode errar." % provedor)

    def _abrir_revisao(self, doc, cab, itens, aviso):
        dlg = Revisao(self, cab, itens, self.dados["rubricas"], aviso, self.fala)
        try:
            ok = dlg.ShowModal() == wx.ID_OK
            cab_final, itens_finais = dlg.resultado, dlg.itens
        finally:
            dlg.Destroy()
        self.lista_oficial.SetFocus()
        if not ok:
            self.avisar("Revisão cancelada. O documento continua na lista; use "
                        "Revisar itens quando quiser.", True)
            return
        documentos.confirmar_revisao(self.banco, doc, cab_final, itens_finais,
                                     self.dados["rubricas"])
        self.recarregar()
        self.agendar_sincronizacao()
        self.avisar("Contracheque confirmado, com %d iten%s." % (
            len(itens_finais), "" if len(itens_finais) == 1 else "s"), True)

    @seguro
    def _revisar_documento(self, _evt=None):
        doc = self._doc_selecionado(self.lista_oficial)
        if doc is None:
            return
        itens = documentos.itens_do_documento(self.banco, doc["id"])
        aviso = ("Itens já confirmados deste documento." if itens else
                 "Este documento ainda não tem itens. Adicione-os à mão.")
        self._abrir_revisao(doc, documentos.cabecalho_do_documento(doc), itens,
                            aviso)

    @seguro
    def _reler_documento(self, _evt=None):
        doc = self._doc_selecionado(self.lista_oficial)
        if doc is None or not self._exigir_conta():
            return
        self._tarefa_doc(
            "Lendo o contracheque com a IA. Pode levar alguns segundos…",
            lambda: documentos.ler_com_ia(self.banco, self.nuvem, doc),
            self._depois_da_leitura)

    @seguro
    def _exportar_documento(self, _evt=None):
        doc = self._doc_selecionado(self.lista_oficial)
        if doc is None or not self._exigir_conta():
            return
        estado = exportacao.rotulo_estado(doc)
        if doc.get("status_extracao") != "confirmado":
            self.avisar("Revise e confirme o contracheque antes de exportar.",
                        True)
            return
        if estado == "Sem líquido a exportar":
            self.avisar(estado + ".", True)
            return
        if doc.get("financeiro_lancamento_id") and wx.MessageBox(
                "%s. Exportar de novo apaga o lançamento anterior no "
                "Financeiro e cria outro. Continuar?" % estado,
                "Exportar de novo", wx.YES_NO | wx.NO_DEFAULT
                | wx.ICON_QUESTION, self) != wx.YES:
            return
        self._tarefa_doc(
            "Buscando bancos e categorias do Controle Financeiro…",
            self.nuvem.listas_financeiro,
            lambda listas: self._abrir_exportacao(doc, listas))

    def _abrir_exportacao(self, doc, listas):
        itens = exportacao.itens_para_exportar(self.banco, doc,
                                               self.dados["rubricas"])
        dlg = Exportacao(
            self, doc, exportacao.proposta(self.banco, doc), itens, listas,
            self.fala, "Líquido: %s. O lançamento é criado já como Pago."
            % regras.formatar_moeda(doc["pagamento_liquido"]))
        try:
            ok = dlg.ShowModal() == wx.ID_OK
            r, itens_finais = dlg.resultado, dlg.itens
        finally:
            dlg.Destroy()
        self.lista_oficial.SetFocus()
        if not ok:
            self.avisar("Exportação cancelada.", True)
            return
        self._tarefa_doc(
            "Enviando ao Controle Financeiro…",
            lambda: exportacao.exportar(
                self.banco, self.nuvem, doc, r["data"], r["banco"],
                r["credor"], r["devedor"], itens_finais),
            self._depois_da_exportacao)

    def _depois_da_exportacao(self, _doc):
        self.recarregar()
        self.agendar_sincronizacao()
        self.avisar("Contracheque exportado para o Controle Financeiro.", True)

    @seguro
    def _excluir_documento(self, _evt=None):
        doc = self._doc_selecionado(self.lista_oficial)
        if doc is None:
            return
        if wx.MessageBox("Excluir este documento e os itens dele?\n\n%s"
                         % doc["nome_arquivo"], "Excluir documento",
                         wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
                         self) != wx.YES:
            return
        self.banco.excluir(DOC, doc["id"])
        try:
            os.remove(documentos.copia_local(doc["id"]))
        except OSError:
            pass
        self.recarregar()
        self.lista_oficial.SetFocus()
        self.avisar("Documento excluído.", True)
        self.agendar_sincronizacao()

    @seguro
    def _abrir_original(self, _evt=None):
        doc = self._doc_selecionado(self.lista_originais)
        if doc is None:
            return
        self._tarefa_doc(
            "Preparando o arquivo…",
            lambda: documentos.arquivo_local(self.nuvem, doc),
            self._abrir_arquivo)

    def _abrir_arquivo(self, caminho):
        os.startfile(caminho)
        self.avisar("Arquivo aberto no programa de PDF.", True)

    @seguro
    def _salvar_original(self, _evt=None):
        doc = self._doc_selecionado(self.lista_originais)
        if doc is None:
            return
        destino = self._escolher_destino(doc["nome_arquivo"] or "contracheque.pdf")
        if not destino:
            self.lista_originais.SetFocus()
            return

        def copiar():
            shutil.copyfile(documentos.arquivo_local(self.nuvem, doc), destino)
            return destino
        self._tarefa_doc("Salvando a cópia…", copiar,
                         lambda d: self.avisar("Cópia salva em %s." % d, True))

    # ------------------------------------------------------------ nuvem
    def iniciar(self):
        self._relogio.Start(INTERVALO_SYNC_MS)
        if getattr(sys, "frozen", False):
            wx.CallLater(ESPERA_ATUALIZACAO_MS, self._verificar_atualizacao, False)
        if self.nuvem.sessao:
            self.sincronizar()
        else:
            self.avisar("Sem conta conectada: os dados ficam só neste "
                        "computador. Use Menu, Sincronização, Entrar com o "
                        "Google.")

    def agendar_sincronizacao(self):
        """Junta várias alterações seguidas num só envio."""
        if not self.nuvem.sessao:
            return
        if self._espera:
            self._espera.Stop()
        self._espera = wx.CallLater(ESPERA_SYNC_MS, self.sincronizar)

    def _em_segundo_plano(self, trabalho, ao_terminar):
        def corpo():
            try:
                resultado, erro = trabalho(), None
            except Exception as e:      # volta para a janela, que sabe tratar
                resultado, erro = None, e
            wx.CallAfter(ao_terminar, resultado, erro)
        threading.Thread(target=corpo, daemon=True).start()

    @seguro
    def _entrar(self, _evt=None):
        self.avisar("Abrindo o navegador para entrar com o Google…", True)

        def terminou(_r, erro):
            if erro is None:
                self.avisar("Conectado como %s." % self.nuvem.email, True)
                self.sincronizar(True)
            elif isinstance(erro, nuvem_mod.LoginCancelado):
                self.avisar("Login cancelado.", True)
            else:
                log.warning("login: %r", erro)
                self.avisar("Não foi possível entrar: %s" % erro, True)
        self._em_segundo_plano(self.nuvem.entrar, terminou)

    @seguro
    def _desconectar(self, _evt=None):
        self.nuvem.sair()
        self.avisar("Desconectado. Os dados continuam neste computador.", True)

    @seguro
    def sincronizar(self, avisar_sempre=False):
        if not self.nuvem.sessao:
            if avisar_sempre:
                self._entrar()
            return
        if self._sincronizando:
            self._de_novo = True
            return
        self._sincronizando = True
        if avisar_sempre:
            self.avisar("Sincronizando…", True)

        def terminou(resultado, erro):
            self._sincronizando = False
            self._tratar_sincronizacao(resultado, erro, avisar_sempre)
            if self._de_novo:
                self._de_novo = False
                self.sincronizar()
        self._em_segundo_plano(lambda: self.nuvem.sincronizar(self.banco),
                               terminou)

    def _tratar_sincronizacao(self, resultado, erro, avisar_sempre):
        if erro is None:
            enviados, baixou = resultado
            if baixou:
                self.recarregar()
            pendentes = len(self.banco.fila())
            texto = ("Sincronizado." if baixou else
                     "Parte das alterações não foi enviada; tentando de novo "
                     "mais tarde.")
            if enviados:
                texto += " %d enviada%s." % (enviados, "" if enviados == 1 else "s")
            if avisar_sempre or not baixou:
                self.avisar(texto, True)
            else:
                self.SetStatusText(texto)
            return
        if isinstance(erro, RuntimeError):      # algo novo entrou na fila
            self._de_novo = True
            return
        if isinstance(erro, nuvem_mod.SemConexao):
            self.SetStatusText("Sem conexão: as alterações ficam guardadas "
                               "neste computador.")
            if avisar_sempre:
                self.avisar("Sem conexão. As alterações ficam guardadas e "
                            "serão enviadas depois.", True)
        elif isinstance(erro, nuvem_mod.SessaoExpirada):
            self.nuvem.sair()
            self.avisar("A sessão expirou. Use Menu, Sincronização, Entrar "
                        "com o Google.", True)
        elif isinstance(erro, nuvem_mod.AcessoNegado):
            self.avisar("Sua conta não tem acesso ao módulo Contracheque.", True)
        else:
            log.warning("sincronização: %r", erro)
            self.avisar("Erro na sincronização: %s" % erro, True)

    # ------------------------------------------------------------ resto
    @seguro
    # ------------------------------------------------------------ ajuda
    @seguro
    def _guia(self, _evt=None):
        self._mostrar_guia("Guia de uso", "guia.txt")

    @seguro
    def _novidades(self, _evt=None):
        self._mostrar_guia("Novidades", "novidades.txt")

    def _mostrar_guia(self, titulo, arquivo):
        dlg = ajuda.Guia(self, titulo, arquivo)
        dlg.ShowModal()
        dlg.Destroy()

    # ---- atualização ----
    @seguro
    def _verificar_agora(self, _evt=None):
        self._verificar_atualizacao(True)

    def _verificar_atualizacao(self, manual):
        def trabalhar():
            try:
                lancamento, erro = atualizacao.consultar(), None
            except atualizacao.ErroAtualizacao as e:
                lancamento, erro = None, str(e)
            wx.CallAfter(self._consultou_atualizacao, lancamento, erro, manual)

        threading.Thread(target=trabalhar, daemon=True).start()

    @seguro
    def _consultou_atualizacao(self, lancamento, erro, manual):
        if manual:
            if erro or not atualizacao.e_mais_nova(lancamento):
                self.avisar(erro or "Você já está com a versão mais recente: %s."
                            % __version__, True)
                return
        elif erro or not atualizacao.deve_avisar_ao_abrir(
                lancamento, preferencias.ler_atualizacao_ignorada()):
            return
        self._oferecer_atualizacao(lancamento)

    def _oferecer_atualizacao(self, lancamento):
        # Não abre por cima de outra janela nem de um menu: tenta de novo depois
        if not self.IsEnabled() or self._menu_aberto or self._doc_ocupado:
            wx.CallLater(ESPERA_ATUALIZACAO_MS, self._oferecer_atualizacao,
                         lancamento)
            return
        programa = config.pasta_do_programa()
        dlg = dialogos.NovaVersao(self, lancamento, bool(programa))
        quer = dlg.ShowModal() == wx.ID_OK
        if dlg.nao_avisar.GetValue():
            preferencias.salvar_atualizacao_ignorada(lancamento.versao)
        dlg.Destroy()
        if quer and programa:
            self._baixar_atualizacao(lancamento, programa)

    def _baixar_atualizacao(self, lancamento, programa):
        barra = dialogos.Progresso(self, "Baixando a atualização",
                                   pode_cancelar=True)
        espera = atualizacao.pasta_de_espera(programa)

        def trabalho(progresso):
            arquivo = atualizacao.baixar(
                lancamento, espera,
                lambda feito, total: progresso(
                    feito * 100 / total if total else None, "Baixando"),
                cancelado=lambda: barra.cancelado)
            progresso(None, "Preparando")
            return atualizacao.extrair(arquivo, os.path.join(espera, "extraido"))

        nova = barra.executar(trabalho)
        erro, cancelado = barra.erro, barra.cancelado
        barra.Destroy()
        if cancelado:
            self.avisar("Atualização cancelada.", True)
        elif erro:
            self.avisar("Atualização não concluída: %s" % erro, True)
        else:
            atualizacao.aplicar(programa, nova)
            self.Close()

    def _sobre(self, _evt=None):
        wx.MessageBox("Contracheque para Windows, versão %s.\n\nCálculo de folha "
                      "de pagamento individual, com os mesmos dados do site."
                      % __version__, "Sobre", wx.OK | wx.ICON_INFORMATION, self)

    def _ao_fechar(self, evt):
        self._relogio.Stop()
        evt.Skip()
