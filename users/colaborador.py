"""Ficha do colaborador: clicar no nome de alguém em qualquer tela abre o cadastro dele (13/12/2026).

Cada um vê até onde o seu nível deixa ("nem todo mundo pode ver tudo do cadastro"):

* ``basico``  — qualquer logado: foto, nome, cargo, setores/lojas e e-mail corporativo.
  Nada de CPF, RG, salário, endereço, PIX, documentos, telefone pessoal ou motivo de afastamento.
* ``equipe``  — a própria pessoa e o gestor dela (gerente/coordenador/supervisor do mesmo setor ou loja):
  + contato, admissão e tempo de casa, contrato, empresa, situação (sem o motivo), férias e aniversário.
* ``gestao``  — quem gere usuários (``can_manage_users``): + hierarquia e o botão para o cadastro completo
  (``manage/users/<id>/profile/``, que continua com a sua própria checagem) e Editar.
"""
import unicodedata
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

DOMINIO_CORPORATIVO = 'redeconfianca.com'
CARGOS_DE_GESTAO = ('GERENTE', 'COORDENADOR', 'SUPERVISOR', 'DIRETOR', 'LIDER', 'GESTOR')


def _norm(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c)).upper()


def _setores(u):
    ids = set(u.sectors.values_list('id', flat=True))
    if u.sector_id:
        ids.add(u.sector_id)
    return ids


def e_gestor_de(quem, alvo):
    """Gerente/coordenador/supervisor que divide setor ou loja com o alvo."""
    if not quem.is_authenticated or quem.pk == alvo.pk:
        return False
    gestor = (quem.nivel_hierarquia >= quem.ESCALA_HIERARQUIA['SUPERVISOR']
              or any(c in _norm(quem.job_title) for c in CARGOS_DE_GESTAO))
    if not gestor:
        from users.module_access import e_do_grupo_gerentes
        gestor = e_do_grupo_gerentes(quem)
    return gestor and bool(_setores(quem) & _setores(alvo))


def nivel(quem, alvo):
    if not quem.is_authenticated:
        return None
    if quem.is_superuser or quem.can_manage_users():
        return 'gestao'
    if quem.pk == alvo.pk or e_gestor_de(quem, alvo):
        return 'equipe'
    return 'basico'


def _tempo_de_casa(admissao, hoje):
    if not admissao or admissao > hoje:
        return ''
    meses = (hoje.year - admissao.year) * 12 + hoje.month - admissao.month - (hoje.day < admissao.day)
    anos, meses = divmod(max(meses, 0), 12)
    partes = []
    if anos:
        partes.append(f'{anos} ano{"s" if anos > 1 else ""}')
    if meses:
        partes.append(f'{meses} {"meses" if meses > 1 else "mês"}')
    return ' e '.join(partes) or 'menos de 1 mês'


@login_required
def ficha(request, user_id):
    User = get_user_model()
    alvo = get_object_or_404(User.objects.select_related('sector').prefetch_related('sectors'), pk=user_id)
    quem = request.user
    n = nivel(quem, alvo)
    hoje = timezone.localdate()
    setores = []
    if alvo.sector:
        setores.append(alvo.sector)
    setores += [s for s in alvo.sectors.all() if s.pk != alvo.sector_id]
    email = alvo.email or ''
    ctx = {
        'alvo': alvo,
        'nivel': n,
        've_equipe': n in ('equipe', 'gestao'),
        've_gestao': n == 'gestao',
        'e_eu': quem.pk == alvo.pk,
        'inativo': not alvo.is_active or alvo.status == getattr(User, 'STATUS_INATIVO', 'INATIVO'),
        'setores': setores,
        'email_corporativo': email if email.lower().endswith('@' + DOMINIO_CORPORATIVO) else '',
        'tempo_de_casa': _tempo_de_casa(alvo.admission_date, hoje),
        'pode_editar': n == 'gestao' and hasattr(quem, 'pode_editar_usuario') and quem.pode_editar_usuario(alvo),
    }
    # Desligado: quem não gere vê só o nome (sem setor, cargo ou contato).
    if ctx['inativo'] and n != 'gestao':
        ctx.update(ve_equipe=False, setores=[], email_corporativo='')
    return render(request, 'users/colaborador_ficha.html', ctx)
