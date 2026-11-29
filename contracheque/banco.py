"""Banco local (SQLite) espelhando as tabelas do servidor, com fila de envio.

Tudo funciona sem internet. Cada alteração grava na hora e entra na fila
(`fila`); a sincronização reenvia a fila em ordem. As chaves são uuid criados
aqui, então reenviar uma linha nunca duplica (o envio é um "upsert" por id)."""
import contextlib
import datetime
import json
import sqlite3
import threading
import uuid

from contracheque import esquema


def agora_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class MesConfirmado(Exception):
    """O mês foi confirmado contra o contracheque oficial: só leitura."""


class Banco:
    def __init__(self, caminho=":memory:"):
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.trava = threading.RLock()
        self._criar()

    def _criar(self):
        with self.trava, self.con:
            for nome, (pk, colunas, _) in esquema.TABELAS.items():
                defs = ", ".join(
                    "%s %s%s" % (c, t, " PRIMARY KEY" if c == pk else "")
                    for c, t in colunas.items())
                self.con.execute("CREATE TABLE IF NOT EXISTS %s (%s)" % (nome, defs))
            self.con.execute(
                "CREATE TABLE IF NOT EXISTS fila (seq INTEGER PRIMARY KEY "
                "AUTOINCREMENT, tabela TEXT NOT NULL, operacao TEXT NOT NULL, "
                "linha_id TEXT NOT NULL, dados TEXT)")
            self.con.execute(
                "CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT)")

    def fechar(self):
        self.con.close()

    # ---- meta ----
    def meta(self, chave, padrao=None):
        with self.trava:
            r = self.con.execute("SELECT valor FROM meta WHERE chave=?",
                                 (chave,)).fetchone()
        return r["valor"] if r else padrao

    def gravar_meta(self, chave, valor):
        with self.trava, self.con:
            self.con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)",
                             (chave, valor))

    # ---- leitura ----
    def listar(self, tabela, **filtros):
        """Linhas como dicionários, na ordem natural da tabela. Filtros por
        igualdade em colunas (`mes_referencia="2026-11-01"`)."""
        pk, colunas, ordem = esquema.TABELAS[tabela]
        onde, args = "", []
        if filtros:
            for c in filtros:
                if c not in colunas:
                    raise KeyError(c)
            onde = " WHERE " + " AND ".join("%s=?" % c for c in filtros)
            args = list(filtros.values())
        with self.trava:
            linhas = self.con.execute(
                "SELECT * FROM %s%s ORDER BY %s, %s" % (tabela, onde, ordem, pk),
                args).fetchall()
        return [self._de_linha(tabela, r) for r in linhas]

    def obter(self, tabela, linha_id):
        pk = esquema.TABELAS[tabela][0]
        with self.trava:
            r = self.con.execute("SELECT * FROM %s WHERE %s=?" % (tabela, pk),
                                 (linha_id,)).fetchone()
        return self._de_linha(tabela, r) if r else None

    @staticmethod
    def _de_linha(tabela, r):
        d = dict(r)
        for c, t in esquema.TABELAS[tabela][1].items():
            if t == esquema.BOOL and d.get(c) is not None:
                d[c] = bool(d[c])
        return d

    # ---- escrita (entra na fila) ----
    def mes_confirmado(self, mes_referencia):
        return bool(self.listar("contracheque_meses_confirmados",
                                mes_referencia=mes_referencia))

    def salvar(self, tabela, dados):
        """Insere ou atualiza (pelo id) e põe na fila. Devolve a linha gravada.
        Lançamentos de mês confirmado são recusados, como no site."""
        pk, colunas, _ = esquema.TABELAS[tabela]
        dados = {c: v for c, v in dados.items() if c in colunas}
        if tabela == "contracheque_lancamentos_mes":
            mes = dados.get("mes_referencia")
            if mes is None and dados.get(pk):
                antigo = self.obter(tabela, dados[pk])
                mes = antigo and antigo["mes_referencia"]
            if mes and self.mes_confirmado(mes):
                raise MesConfirmado(mes)
            dados["updated_at"] = agora_iso()
        if not dados.get(pk):
            dados[pk] = str(uuid.uuid4())
        for c, t in colunas.items():
            if t == esquema.BOOL and dados.get(c) is not None:
                dados[c] = 1 if dados[c] else 0
        with self.trava, self.con:
            atual = self.con.execute(
                "SELECT * FROM %s WHERE %s=?" % (tabela, pk),
                (dados[pk],)).fetchone()
            completo = dict(atual) if atual else {c: None for c in colunas}
            completo.update(dados)
            cols = list(colunas)
            self.con.execute(
                "INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
                % (tabela, ",".join(cols), ",".join("?" * len(cols))),
                [completo[c] for c in cols])
            self._enfileirar(tabela, "salvar", completo[pk], completo)
        return self.obter(tabela, dados[pk])

    def excluir(self, tabela, linha_id):
        pk = esquema.TABELAS[tabela][0]
        if tabela == "contracheque_lancamentos_mes":
            antigo = self.obter(tabela, linha_id)
            if antigo and self.mes_confirmado(antigo["mes_referencia"]):
                raise MesConfirmado(antigo["mes_referencia"])
        with self.trava, self.con:
            self.con.execute("DELETE FROM %s WHERE %s=?" % (tabela, pk),
                             (linha_id,))
            # Itens e divergências saem em cascata no servidor; aqui também
            if tabela == "contracheque_documentos_oficiais":
                for filha in ("contracheque_itens_oficiais",
                              "contracheque_divergencias"):
                    self.con.execute("DELETE FROM %s WHERE documento_id=?" % filha,
                                     (linha_id,))
            self._enfileirar(tabela, "excluir", linha_id, None)

    def _enfileirar(self, tabela, operacao, linha_id, dados):
        # Só a última versão de uma linha precisa ir ao servidor
        self.con.execute("DELETE FROM fila WHERE tabela=? AND linha_id=?",
                         (tabela, linha_id))
        self.con.execute(
            "INSERT INTO fila (tabela, operacao, linha_id, dados) VALUES (?,?,?,?)",
            (tabela, operacao, linha_id,
             json.dumps(dados) if dados is not None else None))

    # ---- fila ----
    def fila(self):
        with self.trava:
            return [dict(seq=r["seq"], tabela=r["tabela"],
                         operacao=r["operacao"], linha_id=r["linha_id"],
                         dados=json.loads(r["dados"]) if r["dados"] else None)
                    for r in self.con.execute("SELECT * FROM fila ORDER BY seq")]

    def concluir(self, seq):
        with self.trava, self.con:
            self.con.execute("DELETE FROM fila WHERE seq=?", (seq,))

    # ---- download ----
    def substituir_tudo(self, dados):
        """Troca o conteúdo pelo do servidor. Só chamar com a fila vazia, para
        não perder alteração ainda não enviada. `dados`: {tabela: [linhas]}."""
        with self.trava, self.con:
            if self.con.execute("SELECT 1 FROM fila LIMIT 1").fetchone():
                raise RuntimeError("há alterações esperando envio")
            for tabela, linhas in dados.items():
                if tabela not in esquema.TABELAS:
                    continue
                colunas = esquema.TABELAS[tabela][1]
                cols = list(colunas)
                self.con.execute("DELETE FROM %s" % tabela)
                self.con.executemany(
                    "INSERT INTO %s (%s) VALUES (%s)"
                    % (tabela, ",".join(cols), ",".join("?" * len(cols))),
                    [[_para_local(colunas[c], l.get(c)) for c in cols]
                     for l in linhas])
            self.con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)",
                             ("ultimo_download", agora_iso()))


def _para_local(tipo, v):
    if v is None:
        return None
    if tipo == esquema.NUMERO:
        return float(v)
    if tipo == esquema.BOOL:
        return 1 if v else 0
    return v if isinstance(v, str) else str(v)
