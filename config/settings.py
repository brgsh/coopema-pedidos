"""
Configurações do Sistema de Pedidos COOPEMA.

Tudo que muda entre máquinas (chave secreta, domínio, debug) vem de variáveis
de ambiente. Em produção elas ficam em /etc/coopema-pedidos/env (lido pelo
systemd); em desenvolvimento, no arquivo .env da raiz do projeto.
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _carregar_env(caminho):
    """Lê um arquivo KEY=valor simples sem sobrescrever o que já está no ambiente."""
    if not caminho.exists():
        return
    for linha in caminho.read_text().splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#') or '=' not in linha:
            continue
        chave, valor = linha.split('=', 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"\''))


_carregar_env(BASE_DIR / '.env')


def _lista(nome, padrao=''):
    return [v.strip() for v in os.environ.get(nome, padrao).split(',') if v.strip()]


DEBUG = os.environ.get('DJANGO_DEBUG', '0') == '1'

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError('Defina DJANGO_SECRET_KEY (veja .env.example).')
    SECRET_KEY = 'apenas-para-desenvolvimento'

ALLOWED_HOSTS = _lista('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1')
CSRF_TRUSTED_ORIGINS = _lista('DJANGO_CSRF_TRUSTED_ORIGINS')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'simple_history',
    'pedidos',
    'cooperados',
    'fornecimentos',
    'atendimento',
    'trator',
    'caderno',
    'gerencial',
    'entregas',
    'assembleias',
    'financeiro',
    'fiscal',
    'recibos',
    'editor_visual',
    'assistente',
    'ghc',
    'protocolos',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'pedidos.offline.IsolamentoOffline',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'pedidos.api_interface.ContratoInterface',
    'pedidos.middleware.TrocaDeSenhaObrigatoria',
    # Grava o usuário logado em cada registro de auditoria.
    'simple_history.middleware.HistoryRequestMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'pedidos.perfis.contexto',
                'atendimento.contexto.novidades',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.environ.get('DJANGO_DB_PATH', BASE_DIR / 'db.sqlite3'),
        'OPTIONS': {
            # IMMEDIATE trava o banco no início da transação: dois pedidos
            # simultâneos não conseguem passar juntos pela checagem de saldo.
            'transaction_mode': 'IMMEDIATE',
            'timeout': 20,
            'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;',
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    # Em produção o nome de cada arquivo leva um código do conteúdo
    # (estilo.3f2a9c.css): quando o arquivo muda, o navegador e o Cloudflare
    # baixam o novo em vez de usar o antigo guardado em cache.
    'staticfiles': {'BACKEND': (
        'whitenoise.storage.CompressedStaticFilesStorage' if DEBUG
        else 'whitenoise.storage.CompressedManifestStaticFilesStorage'
    )},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Arquivos enviados (contratos assinados, AFs). Ficam ao lado do banco, fora de pasta pública:
# só são entregues pelas views que conferem quem pode ver.
MEDIA_ROOT = Path(os.environ.get('DJANGO_MEDIA_ROOT') or Path(DATABASES['default']['NAME']).parent / 'arquivos')
MEDIA_URL = '/arquivos/'
# Modelo de linguagem local (serviço coopema-llm, llama.cpp). Ver assistente/servico.py.
ASSISTENTE_URL = os.environ.get('ASSISTENTE_URL', 'http://127.0.0.1:8090')
ASSISTENTE_SINCRONO = os.environ.get('ASSISTENTE_SINCRONO') == '1'
ASSISTENTE_FORMATO_ALTERACOES = os.environ.get('ASSISTENTE_FORMATO_ALTERACOES', 'enxuto')
ASSISTENTE_LER_ALTERACOES = os.environ.get('ASSISTENTE_LER_ALTERACOES', '1') == '1'
COOPEMA_CONSULTAS_OFICIAIS = os.environ.get('COOPEMA_CONSULTAS_OFICIAIS') == '1'

LOGIN_URL = 'login'
CSRF_FAILURE_VIEW = 'pedidos.api_interface.csrf_failure'
LOGIN_REDIRECT_URL = 'painel'
LOGOUT_REDIRECT_URL = 'login'

# O Cloudflare Tunnel entrega a requisição em HTTP local, mas avisa pelo
# cabeçalho X-Forwarded-Proto que o visitante usou HTTPS.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_AGE = 60 * 60 * 12
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'WARNING'},
}

# Regras de negócio
EMAIL_CONTATO_PEDIDOS = 'coopemars@gmail.com'
# Endereço público (vai dentro do QR das guias de entrega).
COOPEMA_URL = os.environ.get('COOPEMA_URL', 'https://pedidos.bastosborges.adv.br')

# Portal do fornecedor do GHC (só leitura). Sem GHC_SENHA a sincronização para e avisa na tela.
GHC_CNPJ = os.environ.get('GHC_CNPJ', '18.028.147/0001-55')
GHC_SENHA = os.environ.get('GHC_SENHA', '')
GHC_PAUSA = float(os.environ.get('GHC_PAUSA', '1'))
# Portal da Prefeitura de Gravataí (processos digitais; só leitura). Login e senha só no servidor.
PREFEITURA_LOGIN = os.environ.get('PREFEITURA_LOGIN', '')
PREFEITURA_SENHA = os.environ.get('PREFEITURA_SENHA', '')
PREFEITURA_PAUSA = float(os.environ.get('PREFEITURA_PAUSA', '3'))

# E-mail de saída (XML/DANFE ao destinatário). Sem EMAIL_HOST no env, o envio fica desligado e o botão explica.
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', '1') == '1'
EMAIL_TIMEOUT = 30
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER or 'COOPEMA <coopemars@gmail.com>')
EMAIL_RESPOSTA = os.environ.get('EMAIL_RESPOSTA', EMAIL_CONTATO_PEDIDOS)

# Nos testes, senha com hash rápido: cada usuário criado nos testes não precisa pagar o custo de segurança real
# (que existe para proteger senhas de verdade, em produção).
if len(sys.argv) > 1 and sys.argv[1] == 'test':
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
