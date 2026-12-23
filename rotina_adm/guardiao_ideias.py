"""O Inovar dos ADMs das lojas, dentro da Missão Guardião (23/12/2026).

Os ADM's LOJAS saíram do Impulso e a missão "Ideias de Melhoria" pede ideias validadas: "deve ir para o missao guardiao
esse "inovar"". A ideia continua sendo ``impulso.Ideia`` (mesma tabela, mesmo histórico); muda onde ela vive:

* **Quem envia por aqui**: o Guardião que não participa do Impulso. Quem é do Impulso segue no Inovar de lá.
* **Quem avalia**: quem gere a Rotina ADM (Gestor e SUPERADMIN), sem ver de quem é — a mesma regra do Impulso. Ninguém
  avalia a própria. Não validar pede o motivo.
* **Validada** é o status APROVADA, o que a missão conta. Abrir atividade no Kanban do Impulso é opcional, e só para quem
  é gestor de lá.
* A ideia do Guardião sai da fila do Impulso (``fora_do_impulso``); a que já virou atividade continua lá.
"""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from .permissoes import VISUALIZADOR, e_superadmin, papel, pode_gerir

ROTULO = {'NOVA': 'Aguardando avaliação', 'EM_ANALISE': 'Em análise', 'APROVADA': 'Validada', 'ARQUIVADA': 'Não validada'}
CLASSE = {'NOVA': 'parcial', 'EM_ANALISE': 'parcial', 'APROVADA': 'cumprida', 'ARQUIVADA': 'perdida'}
ABERTAS = ('NOVA', 'EM_ANALISE')


def autores():
    """Os Guardiões (e quem tem a Rotina ADM como Visualizador fora de loja) que não participam do Impulso."""
    from impulso.utils import get_participantes_impulso
    from users.models import User

    from .guardiao import guardioes
    from .models import AcessoRotinaAdm
    visual = AcessoRotinaAdm.objects.filter(papel=VISUALIZADOR)
    return (User.objects.filter(is_active=True).filter(
        Q(pk__in=guardioes().order_by().values('pk')) | Q(pk__in=visual.filter(user__isnull=False).values('user_id'))
        | Q(pk__in=User.objects.filter(communication_groups__in=visual.filter(grupo__isnull=False).values('grupo_id')).values('pk')))
        .exclude(pk__in=get_participantes_impulso().order_by().values('pk')))


def _ids_dos_autores():
    return autores().order_by().values('pk')


def envia(user):
    return papel(user) is not None and autores().filter(pk=user.pk).exists()


def fora_do_impulso(ideias):
    """Tira de uma lista de ideias as que são avaliadas na Missão Guardião."""
    return ideias.exclude(autor__in=_ids_dos_autores(), meta_gerada__isnull=True)


def do_guardiao():
    from impulso.models import Ideia
    return Ideia.objects.filter(autor__in=_ids_dos_autores())


def na_fila(user):
    """Quantas esperam a avaliação desta pessoa."""
    return do_guardiao().filter(status__in=ABERTAS).exclude(autor=user).count() if pode_gerir(user) else 0


def abre_atividade(user):
    """Só quem gere o Impulso põe atividade no Kanban de lá."""
    from impulso.utils import is_impulso_manager
    return e_superadmin(user) or is_impulso_manager(user)


def _para_tela(ideias, inicio, fim):
    lista = list(ideias.prefetch_related('participantes', 'anexos').select_related('executor'))
    for i in lista:
        i.rotulo, i.classe = ROTULO.get(i.status, i.status), CLASSE.get(i.status, '')
        i.no_mes = inicio <= timezone.localtime(i.criado_em).date() <= fim
    return lista


def contexto(user, pessoa, inicio, fim):
    """O que a aba mostra: as ideias da própria pessoa e, para quem gere, a fila e as avaliadas do mês."""
    from impulso.models import Ideia
    from impulso.utils import get_colaboradores
    c = {'envia': envia(user), 'fila': [], 'avaliadas': []}
    if c['envia']:
        no_mes = Q(criado_em__date__gte=inicio, criado_em__date__lte=fim)
        c['minhas'] = _para_tela(Ideia.objects.filter(pk__in=Ideia.objects.filter(
            Q(autor=user) | Q(participantes=user)).filter(no_mes | Q(status__in=ABERTAS)).values('pk')).order_by('-criado_em'), inicio, fim)
        for i in c['minhas']:
            i.minha, i.editavel_aqui = i.autor_id == user.pk, i.autor_id == user.pk and i.editavel
    if pode_gerir(user):
        base = do_guardiao().exclude(autor=user)
        c['fila'] = _para_tela(base.filter(status__in=ABERTAS).order_by('criado_em'), inicio, fim)
        c['avaliadas'] = _para_tela(base.exclude(status__in=ABERTAS).filter(
            criado_em__date__gte=inicio, criado_em__date__lte=fim).order_by('-atualizado_em'), inicio, fim)
        c['executores'] = list(get_colaboradores()) if abre_atividade(user) else []
    return c


def formulario(user, ideia=None, escolhidos=()):
    from impulso.models import Ideia
    return {'ideia': ideia, 'editando': bool(ideia and ideia.pk), 'escolhidos': list(escolhidos), 'tipos': Ideia.Tipo.choices,
            'colegas': autores().exclude(pk=user.pk).order_by('first_name', 'last_name'), 'max_colegas': Ideia.MAX_PARTICIPANTES}


def gravar(request, url, ideia=None):
    """Cria ou edita com o que veio no formulário. Devolve (ideia, '') ou (rascunho com o digitado, erro)."""
    from impulso import views as iv
    from impulso.models import Ideia
    campos, erro = iv._campos_da_ideia(request, atual=ideia)
    marcados = [int(x) for x in request.POST.getlist('participantes') if x.isdigit()]
    colegas = list(autores().filter(pk__in=marcados).exclude(pk=request.user.pk))
    tirar = [int(x) for x in request.POST.getlist('tirar_anexo') if x.isdigit()]
    if not erro and len(colegas) > Ideia.MAX_PARTICIPANTES:
        erro = f'Escolha no máximo {Ideia.MAX_PARTICIPANTES} colegas além de você.'
    if not erro:
        erro = iv._erro_dos_anexos_da_ideia(request, ja_tem=ideia.anexos.exclude(pk__in=tirar).count() if ideia else 0)
    if erro:
        return iv._ideia_com_o_digitado(request.POST, ideia), erro
    with transaction.atomic():
        antes = set()
        if ideia is None:
            ideia = Ideia.objects.create(autor=request.user, **campos)
        else:
            atual = Ideia.objects.select_for_update().get(pk=ideia.pk)
            if not atual.editavel:
                return atual, 'Esta ideia já foi avaliada e não pode mais ser editada.'
            ideia = atual
            for campo, valor in campos.items():
                setattr(ideia, campo, valor)
            ideia.save(update_fields=[*campos, 'atualizado_em'])
            ideia.anexos.filter(pk__in=tirar).delete()
            antes = set(ideia.participantes.values_list('pk', flat=True))
        iv._guardar_anexos_da_ideia(request, ideia)
        ideia.participantes.set(colegas)
    novos = [p for p in colegas if p.pk not in antes]
    if novos:
        iv._notify(novos, 'Você entrou em uma ideia', f'{request.user.get_full_name() or request.user.username} incluiu você na '
                   f'ideia sobre "{ideia.setor_impacto}". Validada, ela conta na sua Missão Guardião também.', url)
    return ideia, ''


def avaliar(user, pk, dados, url):
    """Valida ou não valida. Devolve (mensagem, erro)."""
    from impulso import views as iv
    from impulso.models import Ideia
    from impulso.utils import get_colaboradores
    decisao, resposta = dados.get('decisao'), (dados.get('resposta') or '').strip()
    if decisao not in ('validar', 'nao'):
        return '', 'Escolha validar ou não validar.'
    if decisao == 'nao' and not resposta:
        return '', 'Diga o motivo para não validar: quem enviou precisa saber o que faltou.'
    executor = prazo = None
    if decisao == 'validar' and abre_atividade(user):
        quem, ate = (dados.get('executor') or '').strip(), (dados.get('prazo') or '').strip()
        if quem or ate:
            executor = get_colaboradores().filter(pk=int(quem)).first() if quem.isdigit() else None
            try:
                prazo = parse_date(ate)
            except ValueError:
                prazo = None
            if not executor or not prazo:
                return '', 'Para abrir a atividade, escolha quem vai executar e até quando (ou deixe os dois em branco).'
            if prazo < timezone.localdate():
                return '', 'O prazo já passou: escolha uma data de hoje em diante.'
    with transaction.atomic():
        ideia = Ideia.objects.select_for_update().filter(pk__in=do_guardiao().values('pk'), pk=pk).first()
        if ideia is None:
            return '', 'Esta ideia não é avaliada por aqui.'
        if ideia.autor_id == user.pk or ideia.participantes.filter(pk=user.pk).exists():
            return '', 'Você assina esta ideia: outra pessoa precisa avaliar.'
        ideia.status = Ideia.Status.APROVADA if decisao == 'validar' else Ideia.Status.ARQUIVADA
        ideia.resposta_gestor = resposta
        if executor:
            ideia.executor, ideia.prazo = executor, prazo
        ideia.save(update_fields=['status', 'resposta_gestor', 'executor', 'prazo', 'atualizado_em'])
        if executor:
            iv._aplicar_decisao_da_ideia(ideia, True, executor, prazo, user)
    rotulo = ROTULO[ideia.status].lower()
    iv._notify([ideia.autor, *ideia.participantes.all()], 'Sua ideia foi avaliada',
               f'A ideia sobre "{ideia.setor_impacto}" foi {rotulo}.' + (f' Retorno: {resposta}' if resposta else ''), url)
    return f'Ideia {rotulo}.' + (f' Atividade aberta para {executor.get_full_name() or executor.username}.' if executor else ''), ''
