"""Solicitações de C$ (Confiança) esperando aprovação: popup na home e edição pelo criador.

04/12/2026: "Notificar como popup quando tiver Confiança para aprovar, sempre que recarregar a
home (/) para os usuários 3 e 41" e "permita a pessoa que criou a solicitação poder editar".
"""
from decimal import Decimal, InvalidOperation

# Quem recebe o popup na home (pedido do usuário: ids 3 e 41). Os dois são SUPERADMIN, e o gate de
# /popups/ não mostra nada ao SUPERADMIN — por isso este popup vem à parte, só na home e sempre pulável.
APROVADORES_COM_POPUP = (3, 41)

VALOR_MAXIMO = Decimal('1000000')


def pendentes_para_aprovar(user):
    """{'quantidade', 'total', 'solicitantes'} do que esta pessoa pode aprovar agora, ou None.

    Só para quem está em APROVADORES_COM_POPUP e é SUPERADMIN (quem aprova). A própria solicitação
    não conta: ninguém aprova a que criou. Qualquer erro → None (o popup nunca atrapalha a home).
    """
    try:
        if not (user and user.is_authenticated and user.id in APROVADORES_COM_POPUP
                and getattr(user, 'hierarchy', '') == 'SUPERADMIN'):
            return None
        from django.db.models import Count, Sum

        from .models import CSTransaction
        dados = (CSTransaction.objects.filter(status='PENDING', transaction_type='CREDIT')
                 .exclude(created_by=user)
                 .aggregate(quantidade=Count('id'), total=Sum('amount'), solicitantes=Count('user', distinct=True)))
        if not dados['quantidade']:
            return None
        return {'quantidade': dados['quantidade'], 'total': dados['total'] or Decimal('0'),
                'solicitantes': dados['solicitantes']}
    except Exception:
        return None


class EdicaoInvalida(ValueError):
    pass


def pode_editar(transacao, user):
    """Só quem criou, e só enquanto está pendente."""
    return bool(user and user.is_authenticated and transacao.status == 'PENDING'
                and transacao.transaction_type == 'CREDIT' and transacao.created_by_id == user.id)


def ler_edicao(dados):
    """Valida o que veio da tela: {'amount', 'description', 'expiration_date'}. Levanta EdicaoInvalida."""
    from datetime import date

    texto = str(dados.get('amount') or '').strip().replace('C$', '').replace(' ', '')
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    try:
        valor = Decimal(texto)
    except (InvalidOperation, ValueError):
        raise EdicaoInvalida('Valor inválido.')
    if not valor.is_finite() or valor <= 0:
        raise EdicaoInvalida('O valor tem que ser maior que zero.')
    if valor >= VALOR_MAXIMO:
        raise EdicaoInvalida('Valor alto demais.')
    valor = valor.quantize(Decimal('0.01'))

    descricao = str(dados.get('description') or '').strip()
    if not descricao:
        raise EdicaoInvalida('Escreva a descrição da solicitação.')
    if len(descricao) > 200:
        raise EdicaoInvalida('A descrição passa de 200 caracteres.')

    validade = None
    bruto = str(dados.get('expiration_date') or '').strip()
    if bruto:
        try:
            validade = date.fromisoformat(bruto)
        except ValueError:
            raise EdicaoInvalida('Data de validade inválida.')
    return {'amount': valor, 'description': descricao, 'expiration_date': validade}
