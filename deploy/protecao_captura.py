"""Proteção Linux: leases obrigatórias dos arquivos + vigilância do namespace.

Não substituir por flock cooperativo ou somente inotify (que não cobre mmap).
Executar em processo próprio/main thread; falhar se kernel/FS/limites não suportam.
"""
import ctypes
import fcntl
import os
from pathlib import Path
import signal
import stat
import threading
import time


class CapturaRecusada(RuntimeError):
    pass


def exigir(condicao, motivo):
    if not condicao:
        raise CapturaRecusada(motivo)


def relativo(nome):
    p = Path(nome)
    exigir(nome and not p.is_absolute() and '..' not in p.parts and str(p) == nome, 'caminho não permitido')
    return p


class Protecao:
    """Imobiliza conteúdo de arquivos regulares; mudanças de namespace recusam o conjunto.

    Leases de leitura recusam descritores/mapeamentos escritores já abertos e
    notificam/bloqueiam novos open/truncate. Eventos de diretório, overflow,
    perda de watch, SIGIO, deadline ou lease quebrada sempre abortam.
    Não cobre administrador alterando o kernel/FS bruto, FS remotos ou outro DB.
    """
    MASK = 0x00000002 | 0x00000004 | 0x00000008 | 0x00000040 | 0x00000080 | 0x00000100 | 0x00000200 | 0x00000400 | 0x00000800

    def __init__(self, raizes, prazo=30, diretorios_exatos=()):
        self.raizes = [Path(p).resolve(strict=True) for p in raizes]
        self.diretorios_exatos = set(map(Path, diretorios_exatos))
        self.fds, self.dirs = {}, {}
        self.identidades = {}
        self.quebrada = False
        self.limite = time.monotonic() + prazo
        self.notificador = None
        self.anterior = None

    def __enter__(self):
        exigir(threading.current_thread() is threading.main_thread(), 'captura requer processo próprio/main thread')
        exigir(hasattr(fcntl, 'F_SETLEASE'), 'kernel sem leases: captura recusada')
        self.anterior = signal.signal(signal.SIGIO, self._sinal)
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            self._watch = libc.inotify_add_watch
            self._watch.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
            self._watch.restype = ctypes.c_int
            self.notificador = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            exigir(self.notificador >= 0, 'inotify indisponível')
            for root in self.raizes:
                for pasta, dirs, files in os.walk(root, followlinks=False):
                    dirs[:] = sorted(dirs)
                    exigir(not Path(pasta).is_symlink(), 'diretório simbólico não permitido')
                    wd = self._watch(self.notificador, os.fsencode(pasta), self.MASK | 0x01000000 | 0x02000000)
                    exigir(wd >= 0, 'watch indisponível: não publicar captura')
                    self.dirs[Path(pasta)] = os.stat(pasta).st_ino
                    for nome in dirs + files:
                        exigir(not (Path(pasta) / nome).is_symlink(), 'link simbólico não permitido')
            for pasta in sorted(self.diretorios_exatos):
                exigir(pasta.is_dir() and not pasta.is_symlink(), 'diretório de código inválido')
                wd = self._watch(self.notificador, os.fsencode(pasta), self.MASK | 0x01000000 | 0x02000000)
                exigir(wd >= 0, 'watch de código indisponível')
                self.dirs[pasta] = pasta.stat().st_ino
            self.checar()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _sinal(self, signum, frame):
        self.quebrada = True

    def proteger(self, caminho):
        caminho = Path(caminho)
        exigir(caminho not in self.fds, 'arquivo repetido na proteção')
        fd = os.open(caminho, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            s = os.fstat(fd)
            exigir(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, 'arquivo especial/hardlink não permitido')
            exigir(s.st_size <= 1024**3, 'arquivo acima do limite de captura')
            fcntl.fcntl(fd, fcntl.F_SETOWN, os.getpid())
            fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_RDLCK)
            self.fds[caminho] = (fd, (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns))
            self.checar()
            return fd
        except BaseException:
            if caminho not in self.fds:
                os.close(fd)
            raise

    def vigiar_identidade(self, caminho):
        """Banco permanece sob protocolo SQLite, mas não pode ser trocado por rename/cp externo."""
        p = Path(caminho)
        s = p.stat(follow_symlinks=False)
        exigir(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, 'identidade do banco inválida')
        wd = self._watch(self.notificador, os.fsencode(p), 0x4 | 0x400 | 0x800 | 0x02000000)
        exigir(wd >= 0, 'vigilância da identidade do banco indisponível')
        self.identidades[p] = (s.st_dev, s.st_ino)
        self.checar()

    def checar(self):
        exigir(not self.quebrada, 'escritor tentou quebrar lease: conjunto recusado')
        exigir(time.monotonic() < self.limite, 'prazo da captura excedido')
        if self.notificador is not None:
            try:
                evento = os.read(self.notificador, 65536)
            except BlockingIOError:
                evento = b''
            # A máscara solicitada contém só eventos que invalidam; também
            # chegam IN_Q_OVERFLOW/IGNORED/UNMOUNT, todos tratados como falha.
            exigir(not evento, 'alteração/perda de vigilância do diretório: conjunto recusado')
        for p, (fd, antes) in self.fds.items():
            exigir(fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_RDLCK, 'lease perdida ou em quebra')
            s = p.stat(follow_symlinks=False)
            exigir((s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) == antes,
                    'arquivo mudou durante a captura')
        for p, identidade in self.identidades.items():
            s = p.stat(follow_symlinks=False)
            exigir((s.st_dev, s.st_ino) == identidade, 'banco foi substituído durante captura')

    def __exit__(self, *args):
        # Processo dedicado: consumir notificações próprias ainda pendentes
        # antes de restaurar SIG_DFL evita término tardio por SIGIO.
        mascara = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGIO})
        try:
            for fd, _ in self.fds.values():
                # close() também libera a lease, inclusive se unlock falhar.
                try:
                    fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_UNLCK)
                except OSError:
                    pass
                finally:
                    os.close(fd)
            self.fds.clear()
            if self.notificador is not None and self.notificador >= 0:
                os.close(self.notificador)
                self.notificador = None
            while signal.SIGIO in signal.sigpending():
                signal.sigtimedwait({signal.SIGIO}, 0)
            if self.anterior is not None:
                signal.signal(signal.SIGIO, self.anterior)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mascara)
