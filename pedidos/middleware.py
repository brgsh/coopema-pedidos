from django.shortcuts import redirect

# Páginas liberadas enquanto a senha provisória não foi trocada.
LIBERADAS = ('trocar_senha', 'logout', 'login', 'service_worker', 'manifesto', 'offline',
             'api_contexto', 'api_senha', 'api_logout')


def cadastro_com_senha(user):
    """O cadastro (colégio ou cooperado) que guarda a marca de senha provisória deste usuário."""
    return getattr(user, 'cliente', None) or getattr(user, 'cooperado', None)


class TrocaDeSenhaObrigatoria:
    """Colégio ou cooperado com senha provisória só consegue usar a tela de trocar a senha."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = request.user
        if not user.is_authenticated or request.resolver_match.url_name in LIBERADAS:
            return None
        cadastro = cadastro_com_senha(user)
        if cadastro is not None and cadastro.trocar_senha:
            return redirect('trocar_senha')
        return None
