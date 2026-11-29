"""Fala direta pelo leitor de tela: NVDA ou JAWS. Sem nenhum, não faz nada.

NVDA: a DLL nvdaControllerClient do pacote accessible-output2, por ctypes.
JAWS: o objeto COM FreedomSci.JawsApi, pelo comtypes; só é criado se a janela
do JAWS (classe JFWUI2) existir. O leitor é escolhido a cada fala, porque a
pessoa pode trocar de leitor com o app aberto.
"""
import ctypes
import importlib.util
import logging
import os
import threading

log = logging.getLogger("contracheque.fala")


class Fala:
    def __init__(self):
        self.lib = None            # DLL do NVDA
        self.leitor = ""           # "nvda" ou "jaws": o da ultima fala
        self._jaws_local = threading.local()   # um objeto COM por thread
        self._jaws_motivo = ""
        try:
            spec = importlib.util.find_spec("accessible_output2")
            if spec and spec.origin:
                caminho = os.path.join(os.path.dirname(spec.origin), "lib",
                                       "nvdaControllerClient64.dll")
                self.lib = ctypes.WinDLL(caminho)
                self.lib.nvdaController_speakText.argtypes = [ctypes.c_wchar_p]
        except Exception as e:
            log.info("fala direta pelo NVDA indisponível: %r", e)

    def _nvda_ativo(self):
        if self.lib is None:
            return False
        try:
            return self.lib.nvdaController_testIfRunning() == 0
        except Exception:
            return False

    @staticmethod
    def _jaws_rodando():
        try:
            return bool(ctypes.windll.user32.FindWindowW("JFWUI2", None))
        except Exception:
            return False

    def _jaws(self):
        """O objeto COM do JAWS desta thread, ou None."""
        if not self._jaws_rodando():
            return None
        obj = getattr(self._jaws_local, "obj", None)
        if obj is not None:
            return obj
        try:
            import comtypes
            import comtypes.client
            try:
                comtypes.CoInitialize()   # threads fora da principal
            except OSError:
                pass
            obj = comtypes.client.CreateObject("FreedomSci.JawsApi",
                                               dynamic=True)
        except Exception as e:
            motivo = "erro ao ligar ao JAWS: %r" % e
            if motivo != self._jaws_motivo:   # so registra quando muda
                self._jaws_motivo = motivo
                log.info("fala pelo JAWS indisponível: %s", motivo)
            return None
        self._jaws_local.obj = obj
        return obj

    def _leitor_ativo(self):
        """("nvda", None), ("jaws", objeto) ou (None, None)."""
        if self._nvda_ativo():
            return "nvda", None
        obj = self._jaws()
        if obj is not None:
            return "jaws", obj
        return None, None

    def ativa(self):
        return self._leitor_ativo()[0] is not None

    def falar(self, texto, interromper=False):
        if not texto:
            return
        leitor, obj = self._leitor_ativo()
        if leitor is None:
            return
        if leitor != self.leitor:
            self.leitor = leitor
            log.info("fala pelo %s", leitor.upper())
        try:
            if leitor == "nvda":
                if interromper:
                    self.lib.nvdaController_cancelSpeech()
                self.lib.nvdaController_speakText(texto)
            else:
                # os espacos no comeco evitam que o JAWS corte o inicio
                obj.SayString("      %s" % texto, bool(interromper))
        except Exception as e:
            log.warning("erro ao falar: %r", e)
            if leitor == "jaws":
                self._jaws_local.obj = None   # liga de novo na proxima
