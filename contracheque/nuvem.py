"""Login com Google e download dos dados do Supabase, sem interface.

O login abre o navegador padrão e recebe a resposta num endereço local
(fluxo PKCE). A sessão fica guardada cifrada com DPAPI, presa à conta do
Windows. Chamadas de rede rodam fora da thread da janela.
"""
import base64
import ctypes
from ctypes import wintypes
import email.utils
import hashlib
import http.server
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from contracheque import __version__, config, esquema

log = logging.getLogger("contracheque.nuvem")
TAMANHO_PAGINA = 1000
# A Cloudflare recusa (erro 1010) o nome padrão do urllib, "Python-urllib"
IDENTIFICACAO = "ContrachequeWindows/" + __version__
TEMPO_REDE = 30
TEMPO_ARQUIVO = 120
TEMPO_IA = 180
TEMPO_LOGIN = 300


class SemConexao(Exception):
    pass


class SessaoExpirada(Exception):
    pass


class AcessoNegado(Exception):
    pass


class ErroServidor(Exception):
    pass


class LoginCancelado(Exception):
    pass


class ErroLeituraIA(Exception):
    pass


class ErroItensFinanceiro(Exception):
    """O lançamento foi criado no Financeiro, mas os itens não."""

    def __init__(self, lancamento_id, motivo):
        super().__init__(motivo)
        self.lancamento_id = lancamento_id


# ---- DPAPI ----
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(funcao, dados):
    buffer = ctypes.create_string_buffer(dados, len(dados))
    entrada = _Blob(len(dados), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    saida = _Blob()
    if not funcao(ctypes.byref(entrada), None, None, None, None, 0,
                  ctypes.byref(saida)):
        raise OSError("DPAPI falhou")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)


def cifrar(dados):
    return _dpapi(ctypes.windll.crypt32.CryptProtectData, dados)


def decifrar(dados):
    return _dpapi(ctypes.windll.crypt32.CryptUnprotectData, dados)


# ---- relógio ----
_defasagem = None


def _anotar_relogio(cabecalho_date):
    """Segundos que somados à hora deste computador dão a hora do servidor."""
    global _defasagem
    try:
        servidor = email.utils.parsedate_to_datetime(cabecalho_date).timestamp()
    except (TypeError, ValueError):
        return
    _defasagem = servidor - time.time()


def defasagem():
    """None até a primeira resposta do servidor."""
    return _defasagem


# ---- HTTP ----
def _pedir(url, corpo=None, cabecalhos=None, abrir=urllib.request.urlopen,
           metodo=None):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    pedido = urllib.request.Request(url, data=dados, method=metodo, headers={
        "apikey": config.SUPABASE_KEY, "Content-Type": "application/json",
        "User-Agent": IDENTIFICACAO, **(cabecalhos or {})})
    try:
        with abrir(pedido, timeout=TEMPO_REDE) as r:
            _anotar_relogio(r.headers.get("Date"))
            return json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        texto = e.read().decode(errors="replace")[:300]
        log.warning("HTTP %s em %s: %s", e.code, url.split("?")[0], texto)
        # Só isto derruba a sessão; outro erro não pode tirar a pessoa da conta.
        if e.code == 401 or (e.code == 400 and "/auth/v1/" in url):
            raise SessaoExpirada(texto) from e
        raise ErroServidor("O servidor respondeu %s." % e.code) from e
    except (urllib.error.URLError, socket.timeout, TimeoutError,
            ConnectionError) as e:
        raise SemConexao(str(e)) from e


def _pedir_bytes(url, token, metodo="GET", dados=None, tipo=None,
                 ignorar_404=False, ignorar_duplicado=False):
    """Para arquivos: a resposta e o corpo não são JSON."""
    cabecalhos = {"apikey": config.SUPABASE_KEY, "User-Agent": IDENTIFICACAO,
                  "Authorization": "Bearer " + token}
    if tipo:
        cabecalhos["Content-Type"] = tipo
    pedido = urllib.request.Request(url, data=dados, method=metodo,
                                    headers=cabecalhos)
    try:
        with urllib.request.urlopen(pedido, timeout=TEMPO_ARQUIVO) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        texto = e.read().decode(errors="replace")[:300]
        log.warning("HTTP %s em arquivo: %s", e.code, texto)
        if ignorar_404 and ("not_found" in texto or e.code == 404):
            return b""
        # Reenvio de um arquivo que já tinha chegado antes de a conexão cair
        if ignorar_duplicado and ("Duplicate" in texto or "already exists" in texto):
            return b""
        if e.code == 401:
            raise SessaoExpirada(texto) from e
        raise ErroServidor("O servidor respondeu %s." % e.code) from e
    except (urllib.error.URLError, socket.timeout, TimeoutError,
            ConnectionError) as e:
        raise SemConexao(str(e)) from e


def _pkce():
    verificador = base64.urlsafe_b64encode(secrets.token_bytes(48)) \
        .rstrip(b"=").decode()
    desafio = base64.urlsafe_b64encode(
        hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
    return verificador, desafio


PAGINA_RETORNO = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<title>%s</title><h1>%s</h1><p>%s</p></html>"""


class _Retorno(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        partes = urllib.parse.urlsplit(self.path)
        if partes.path != "/callback":
            self.send_error(404)
            return
        q = urllib.parse.parse_qs(partes.query)
        self.server.codigo = (q.get("code") or [""])[0]
        self.server.erro = (q.get("error_description") or q.get("error")
                            or [""])[0]
        if self.server.codigo:
            t, m = "Login concluído", "Pode fechar esta aba e voltar ao programa."
        else:
            t, m = "Login não concluído", "Volte ao programa e tente de novo."
        corpo = (PAGINA_RETORNO % (t, t, m)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *args):
        pass


class Nuvem:
    def __init__(self):
        self.sessao = self._ler_sessao()
        self.permissoes = None
        self._cancelar = threading.Event()

    # ---- sessão ----
    def _ler_sessao(self):
        try:
            with open(config.caminho_sessao(), "rb") as f:
                return json.loads(decifrar(f.read()).decode())
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            log.warning("sessão guardada ilegível: %r", e)
            return None

    def _guardar_sessao(self, resposta):
        self.sessao = {
            "access_token": resposta["access_token"],
            "refresh_token": resposta["refresh_token"],
            "expires_at": time.time() + resposta.get("expires_in", 3600),
            "user_id": resposta["user"]["id"],
            "email": resposta["user"].get("email", ""),
        }
        temporario = config.caminho_sessao() + ".tmp"
        with open(temporario, "wb") as f:
            f.write(cifrar(json.dumps(self.sessao).encode()))
        os.replace(temporario, config.caminho_sessao())

    def sair(self):
        self.sessao = None
        try:
            os.remove(config.caminho_sessao())
        except FileNotFoundError:
            pass

    @property
    def email(self):
        return self.sessao["email"] if self.sessao else ""

    # ---- login ----
    def cancelar_login(self):
        self._cancelar.set()

    def entrar(self):
        """Bloqueia até o login terminar; chamar fora da thread da janela."""
        self._cancelar.clear()
        verificador, desafio = _pkce()
        try:
            servidor = http.server.HTTPServer(
                ("127.0.0.1", config.PORTA_LOGIN), _Retorno)
        except OSError as e:
            raise ErroServidor("A porta do login já está em uso.") from e
        servidor.timeout = 0.5
        servidor.codigo = servidor.erro = ""
        url = config.SUPABASE_URL + "/auth/v1/authorize?" + urllib.parse.urlencode({
            "provider": "google", "redirect_to": config.URL_RETORNO,
            "code_challenge": desafio, "code_challenge_method": "s256"})
        try:
            webbrowser.open(url)
            limite = time.time() + TEMPO_LOGIN
            while not (servidor.codigo or servidor.erro):
                if self._cancelar.is_set() or time.time() > limite:
                    raise LoginCancelado()
                servidor.handle_request()
        finally:
            servidor.server_close()
        if servidor.erro:
            raise ErroServidor(servidor.erro)
        resposta = _pedir(
            config.SUPABASE_URL + "/auth/v1/token?grant_type=pkce",
            {"auth_code": servidor.codigo, "code_verifier": verificador})
        self._guardar_sessao(resposta)

    def _token_valido(self):
        if not self.sessao:
            raise SessaoExpirada("sem sessão")
        if self.sessao["expires_at"] - time.time() < 60:
            resposta = _pedir(
                config.SUPABASE_URL + "/auth/v1/token?grant_type=refresh_token",
                {"refresh_token": self.sessao["refresh_token"]})
            self._guardar_sessao(resposta)
        return self.sessao["access_token"]
    # ---- dados ----
    def _tabela(self, tabela, token, pedir=_pedir):
        linhas, deslocamento = [], 0
        while True:
            q = urllib.parse.urlencode({
                "select": "*", "user_id": "eq." + self.sessao["user_id"],
                "order": "user_id" if tabela == "contracheque_config_exportacao" else "id",
                "limit": TAMANHO_PAGINA, "offset": deslocamento})
            pagina = pedir("%s/rest/v1/%s?%s" % (config.SUPABASE_URL, tabela, q),
                           cabecalhos={"Authorization": "Bearer " + token})
            linhas += pagina
            if len(pagina) < TAMANHO_PAGINA:
                return linhas
            deslocamento += TAMANHO_PAGINA

    def conferir_acesso(self, token):
        q = urllib.parse.urlencode({
            "select": "habilitado,ai_enabled,documents_enabled",
            "user_id": "eq." + self.sessao["user_id"],
            "modulo": "eq." + config.MODULO})
        linhas = _pedir("%s/rest/v1/profiles_modulos?%s"
                        % (config.SUPABASE_URL, q),
                        cabecalhos={"Authorization": "Bearer " + token})
        if not linhas or linhas[0].get("habilitado") is not True:
            raise AcessoNegado()
        # Como no site: só "false" desliga
        self.permissoes = dict(ia=linhas[0].get("ai_enabled") is not False,
                               documentos=linhas[0].get("documents_enabled") is not False)

    # ---- envio da fila ----
    def enviar_item(self, item, token, pedir=_pedir):
        """Reenviar o mesmo item é sempre seguro (upsert por id / delete)."""
        tabela = item["tabela"]
        pk = esquema.TABELAS[tabela][0]
        cab = {"Authorization": "Bearer " + token}
        if item["operacao"] == "excluir":
            filtro = {pk: "eq." + item["linha_id"],
                      "user_id": "eq." + self.sessao["user_id"]}
            pedir("%s/rest/v1/%s?%s" % (config.SUPABASE_URL, tabela,
                                        urllib.parse.urlencode(filtro)),
                  cabecalhos=dict(cab, Prefer="return=minimal"), metodo="DELETE")
            return
        dados = {c: v for c, v in item["dados"].items()
                 if c not in esquema.SO_SERVIDOR}
        for c, t in esquema.TABELAS[tabela][1].items():
            if t == esquema.BOOL and dados.get(c) is not None:
                dados[c] = bool(dados[c])
        # id do lançamento no Financeiro é bigint; o banco local guarda REAL
        if dados.get("financeiro_lancamento_id") is not None:
            dados["financeiro_lancamento_id"] = int(dados["financeiro_lancamento_id"])
        dados["user_id"] = self.sessao["user_id"]
        pedir("%s/rest/v1/%s?on_conflict=%s" % (config.SUPABASE_URL, tabela, pk),
              corpo=dados,
              cabecalhos=dict(cab, Prefer="resolution=merge-duplicates,return=minimal"),
              metodo="POST")

    def sincronizar(self, banco, pedir=_pedir):
        """Envia a fila em ordem; se esvaziou, baixa tudo e troca o banco local.
        Erro do servidor num item deixa o resto na fila (a ordem importa:
        documento antes dos itens que o apontam). Devolve (enviados, baixou)."""
        token = self._token_valido()
        self.conferir_acesso(token)
        enviados = 0
        for item in banco.fila():
            try:
                self.enviar_item(item, token, pedir)
            except ErroServidor as e:
                log.warning("%s %s não enviado: %s", item["tabela"],
                            item["linha_id"], e)
                return enviados, False
            banco.concluir(item["seq"])
            enviados += 1
        banco.substituir_tudo(self.baixar_tudo(token, pedir))
        return enviados, True

    def baixar_tudo(self, token=None, pedir=_pedir):
        token = token or self._token_valido()
        return {t: self._tabela(t, token, pedir) for t in esquema.TABELAS}

    # ---- Controle Financeiro (mesmo projeto Supabase; sem fila, só online) ----
    def _rest(self, caminho, corpo=None, metodo=None, devolver=False,
              pedir=_pedir):
        cab = {"Authorization": "Bearer " + self._token_valido()}
        if devolver:
            cab["Prefer"] = "return=representation"
        elif corpo is not None or metodo == "DELETE":
            cab["Prefer"] = "return=minimal"
        return pedir(config.SUPABASE_URL + "/rest/v1/" + caminho, corpo=corpo,
                     cabecalhos=cab, metodo=metodo)

    def listas_financeiro(self):
        """Categorias e bancos já cadastrados no Controle Financeiro."""
        linhas = self._rest("financeiro_opcoes_listas?" + urllib.parse.urlencode({
            "select": "campo,valor", "campo": "in.(categoria,banco)",
            "limit": TAMANHO_PAGINA})) or []
        pegar = lambda campo: sorted(
            {l["valor"] for l in linhas if l["campo"] == campo},
            key=str.casefold)
        return dict(categorias=pegar("categoria"), bancos=pegar("banco"))

    def excluir_lancamento_financeiro(self, lancamento_id):
        self._rest("financeiro_lancamentos?" + urllib.parse.urlencode({
            "id": "eq.%s" % int(lancamento_id),
            "user_id": "eq." + self.sessao["user_id"]}), metodo="DELETE")

    def criar_lancamento_financeiro(self, lancamento, itens):
        """Cria o lançamento e depois os itens. Devolve o id novo. Se só os
        itens falharem, levanta ErroItensFinanceiro(id) (o lançamento ficou)."""
        uid = self.sessao["user_id"]
        criado = self._rest("financeiro_lancamentos",
                            dict(lancamento, user_id=uid), "POST", True)
        novo = (criado[0] if isinstance(criado, list) else criado)["id"]
        try:
            if itens:
                self._rest("financeiro_itens_lancamento", [
                    dict(i, lancamento_id=novo, user_id=uid, ordem=n)
                    for n, i in enumerate(itens)], "POST")
        except (ErroServidor, SemConexao) as e:
            raise ErroItensFinanceiro(novo, str(e)) from e
        return novo

    def registrar_opcoes_financeiro(self, opcoes):
        """Sugestões para os próximos lançamentos; falhar aqui não atrapalha."""
        uid = self.sessao["user_id"]
        for campo, valor in opcoes:
            try:
                self._rest("financeiro_opcoes_listas?on_conflict=user_id,campo,valor",
                           dict(user_id=uid, campo=campo, valor=valor), "POST")
            except Exception as e:
                log.warning("opção %s não registrada: %r", campo, e)

    # ---- documentos (bucket) ----
    def _url_arquivo(self, caminho):
        return "%s/storage/v1/object/%s/%s" % (
            config.SUPABASE_URL, config.BUCKET_DOCUMENTOS,
            urllib.parse.quote(caminho))

    def caminho_novo_documento(self, nome):
        seguro = re.sub(r"[^a-zA-Z0-9._-]", "_", nome)
        return "%s/%d-%s" % (self.sessao["user_id"], int(time.time() * 1000), seguro)

    def enviar_arquivo(self, caminho, dados, mime):
        _pedir_bytes(self._url_arquivo(caminho), self._token_valido(),
                     metodo="POST", dados=dados,
                     tipo=mime or "application/octet-stream",
                     ignorar_duplicado=True)

    def baixar_arquivo(self, caminho):
        return _pedir_bytes(self._url_arquivo(caminho), self._token_valido())

    # ---- rotas do Worker (as mesmas que o site usa) ----
    def _worker(self, rota):
        """POST sem corpo, com o token da sessão. Devolve (status, json)."""
        pedido = urllib.request.Request(
            config.URL_WORKER + rota, method="POST",
            headers={"User-Agent": IDENTIFICACAO,
                     "Authorization": "Bearer " + self._token_valido()})
        try:
            with urllib.request.urlopen(pedido, timeout=TEMPO_REDE) as r:
                return r.status, json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            texto = e.read().decode(errors="replace")
            log.warning("worker %s: HTTP %s: %s", rota, e.code, texto[:300])
            try:
                return e.code, json.loads(texto)
            except ValueError:
                return e.code, {}
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                ConnectionError) as e:
            raise SemConexao(str(e)) from e

    def checar_acesso_documentos(self):
        """Como o site antes de enviar um PDF: o Worker diz se a conta pode."""
        status, resposta = self._worker("/api/checar-acesso-documentos")
        if status != 200:
            raise AcessoNegado(resposta.get("error")
                               or "Sua conta não pode enviar documentos.")

    def contar_uso_ia(self):
        """Depois de uma leitura bem-sucedida; falhar aqui não atrapalha."""
        try:
            self._worker("/api/incrementar-ai-calls")
        except Exception as e:
            log.warning("não foi possível contar o uso da IA: %r", e)

    def buscar_na_web(self, rota, corpo):
        """Busca de tabela oficial ou salário mínimo: o Worker consulta a web
        com a IA e devolve o que achou, para a pessoa revisar. Depois de uma
        busca bem-sucedida conta o uso da IA."""
        pedido = urllib.request.Request(
            config.URL_WORKER + rota, data=json.dumps(corpo).encode(),
            method="POST", headers={
                "Content-Type": "application/json", "User-Agent": IDENTIFICACAO,
                "Authorization": "Bearer " + self._token_valido()})
        try:
            with urllib.request.urlopen(pedido, timeout=TEMPO_IA) as r:
                resposta = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            texto = e.read().decode(errors="replace")
            log.warning("busca %s: HTTP %s: %s", rota, e.code, texto[:300])
            try:
                resposta = json.loads(texto)
            except ValueError:
                resposta = {"error": "O servidor respondeu %s." % e.code}
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                ConnectionError) as e:
            raise SemConexao(str(e)) from e
        if resposta.get("error"):
            raise ErroLeituraIA(resposta["error"])
        self.contar_uso_ia()
        return resposta

    def buscar_tabela_oficial(self, tipo, competencia):
        return self.buscar_na_web("/api/buscar-tabela-oficial", {
            "tipo": tipo, "competenciaReferencia": competencia})

    def buscar_salario_minimo(self, competencia):
        return self.buscar_na_web("/api/buscar-salario-minimo", {
            "competenciaReferencia": competencia})

    # ---- leitura por IA ----
    def ler_contracheque(self, pdf_bytes):
        """Manda o PDF ao Worker do site (que tem as chaves de IA) e devolve o
        que foi lido: mesReferencia, itens, totais... Levanta ErroLeituraIA
        com a mensagem do Worker."""
        corpo = json.dumps(
            {"arquivoBase64": base64.b64encode(pdf_bytes).decode()}).encode()
        pedido = urllib.request.Request(
            config.URL_LEITURA_IA, data=corpo, method="POST",
            headers={"Content-Type": "application/json",
                     "User-Agent": IDENTIFICACAO,
                     "Authorization": "Bearer " + self._token_valido()})
        try:
            with urllib.request.urlopen(pedido, timeout=TEMPO_IA) as r:
                resposta = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            texto = e.read().decode(errors="replace")
            log.warning("leitura por IA: HTTP %s: %s", e.code, texto[:300])
            try:
                resposta = json.loads(texto)
            except ValueError:
                resposta = {"error": "O servidor respondeu %s." % e.code}
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                ConnectionError) as e:
            raise SemConexao(str(e)) from e
        if resposta.get("error"):
            raise ErroLeituraIA(resposta["error"])
        return resposta