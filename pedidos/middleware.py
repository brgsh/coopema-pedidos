from django.shortcuts import redirect

# Páginas liberadas enquanto a senha provisória não foi trocada.
LIBERADAS = ('trocar_senha', 'logout', 'login')


class TrocaDeSenhaObrigatoria:
    """Cliente com senha provisória só consegue usar a tela de trocar a senha."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = request.user
        if not user.is_authenticated or request.resolver_match.url_name in LIBERADAS:
            return None
        cliente = getattr(user, 'cliente', None)
        if cliente is not None and cliente.trocar_senha:
            return redirect('trocar_senha')
        return None
