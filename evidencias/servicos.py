"""Regras das evidências: sorteio da semana, envio do print, aprovação, reprovação e conversa."""
import hashlib
import io
import logging
import random
from collections import Counter, defaultdict
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import DIAS, Configuracao, Envio, GestorEvidencias, Mensagem, Pedido
from .permissoes import e_gestor, e_superadmin

logger = logging.getLogger(__name__)
_sorte = random.SystemRandom()

TAMANHO_MAXIMO = 15 * 1024 * 1024
PIXELS_MAXIMOS = 40_000_000          # acima disto não reduz no servidor: abrir a imagem ocuparia memória demais
FORMATOS = {'PNG': ('.png', 'image/png'), 'JPEG': ('.jpg', 'image/jpeg'), 'WEBP': ('.webp', 'image/webp')}


class ErroEvidencia(Exception):
    """Mensagem para a tela."""


def nome(u):
    return ((u.get_full_name() or u.username) if u else '').strip() or 'Alguém'


def segunda(dia):
    return dia - timedelta(days=dia.weekday())


def _avisar(user, titulo, mensagem, pedido):
    """Notificação do portal (e push do app). Nunca derruba quem chamou."""
    from core.models import Notification
    try:
        with transaction.atomic():
            Notification.objects.create(user=user, title=titulo[:200], message=mensagem, notification_type='SYSTEM',
                                        related_object_id=pedido.pk, related_url=f'/evidencias/{pedido.pk}/')
    except Exception:  # noqa: BLE001
        logger.exception('Evidências: aviso do pedido %s não saiu', pedido.pk)


# ---------------------------------------------------------------------------
# Sorteio
# ---------------------------------------------------------------------------
def _fora_da_semana(user, hoje, solides):
    """Férias ou afastamento: não dá para cobrar print de quem não está trabalhando."""
    if user.status == user.STATUS_AFASTADO or user.is_on_vacation:
        return True
    from tangerino import ferias
    try:
        return bool(ferias.esta_de_ferias(user, hoje) if solides else ferias._planilha('lancamento_em_gozo', user, hoje))
    except Exception:  # noqa: BLE001 — sem a Sólides, segue o sorteio
        logger.warning('Evidências: não deu para conferir as férias de %s', user.pk)
        return False


def participantes(cfg, hoje):
    """[(usuário, sistemas liberados)] de quem entra no sorteio."""
    from acess.models import Colaborador
    from quadro_hc.models import AjusteHC
    try:
        with transaction.atomic():
            afastados = set(AjusteHC.objects.exclude(afastamento='').values_list('colaborador_id', flat=True))
    except Exception:  # noqa: BLE001
        afastados = set()
    from tangerino import ferias
    try:
        ferias.listar_ferias()
        solides = True
    except Exception:  # noqa: BLE001 — fora do ar: uma tentativa só, e não uma por pessoa; vale a planilha do DP
        logger.warning('Evidências: sorteio sem as férias da Sólides')
        solides = False
    fichas = (Colaborador.objects.filter(status=Colaborador.ATIVO, user__is_active=True,
                                         user__hierarchy__in=cfg.hierarquias or [])
              .select_related('user', 'user__sector').order_by('pk'))
    saida = []
    for f in fichas:
        liberados = [s for s in cfg.sistemas or [] if f.status_de(s) == 'OK']
        if liberados and not f.user.is_superuser and f.user_id not in afastados and not _fora_da_semana(f.user, hoje, solides):
            saida.append((f.user, liberados))
    return saida


def escolher(sistemas, usados, quantos):
    """Sorteia ``quantos`` sistemas; os que a pessoa mandou menos vezes saem primeiro, então ela passa por todos."""
    return sorted(sistemas, key=lambda s: (usados.get(s, 0), _sorte.random()))[:quantos]


def sortear(hoje=None):
    """Sorteia a semana para quem ainda não tem. Pode rodar todo dia: não repete e não troca o que já saiu."""
    hoje = hoje or timezone.localdate()
    cfg = Configuracao.atual()
    if not cfg.ativo:
        raise ErroEvidencia('O módulo está desligado.')
    semana = segunda(hoje)
    prazo = semana + timedelta(days=cfg.dia_limite)
    if hoje > prazo:
        raise ErroEvidencia('O prazo desta semana já passou. O próximo sorteio é na semana que vem.')
    gente = participantes(cfg, hoje)      # pode consultar a Sólides (férias): fora da transação
    with transaction.atomic():
        Configuracao.objects.select_for_update().get(pk=1)      # um sorteio por vez
        usados, desta = defaultdict(Counter), defaultdict(set)
        for uid, sistema, sem in (Pedido.objects.filter(colaborador__in=[u for u, _s in gente])
                                  .values_list('colaborador_id', 'sistema', 'semana')):
            usados[uid][sistema] += 1
            if sem == semana:
                desta[uid].add(sistema)
        novos = []
        for user, liberados in gente:
            faltam = cfg.por_semana - len(desta[user.pk])
            if faltam > 0:
                livres = [s for s in liberados if s not in desta[user.pk]]
                novos += [Pedido(colaborador=user, setor=user.sector, sistema=s, semana=semana, prazo=prazo)
                          for s in escolher(livres, usados[user.pk], faltam)]
        for p in novos:
            p.save()
    for p in novos:
        _avisar(p.colaborador, f'Evidência da semana: {p.sistema}',
                f'Envie o print do {p.sistema} funcionando até {p.prazo:%d/%m}.', p)
    return len(novos)


def lembrar(hoje):
    """No dia do prazo, um aviso para quem ainda não mandou."""
    if not Configuracao.objects.filter(pk=1).exclude(ultimo_lembrete=hoje).update(ultimo_lembrete=hoje):
        return 0
    faltam = Pedido.objects.filter(status__in=Pedido.A_ENVIAR, prazo=hoje, colaborador__is_active=True)
    n = 0
    for p in faltam.select_related('colaborador'):
        _avisar(p.colaborador, f'Hoje é o prazo da evidência: {p.sistema}',
                f'Ainda falta o print do {p.sistema} funcionando.', p)
        n += 1
    return n


def tarefa_diaria(hoje=None):
    """Todo dia: sorteia a partir do dia marcado (e pega quem voltou de férias) e lembra no dia do prazo."""
    hoje = hoje or timezone.localdate()
    cfg = Configuracao.atual()
    if not cfg.ativo:
        return 'Módulo desligado.'
    novos = sortear(hoje) if cfg.dia_sorteio <= hoje.weekday() <= cfg.dia_limite else 0
    return f'{novos} evidência(s) pedida(s) e {lembrar(hoje)} lembrete(s).'


# ---------------------------------------------------------------------------
# Envio, avaliação e conversa
# ---------------------------------------------------------------------------
def _travar(pk):
    p = Pedido.objects.select_for_update().filter(pk=pk).first()
    if not p:
        raise ErroEvidencia('Esta evidência não existe mais.')
    return p


def _ler_imagem(arquivo):
    from PIL import Image
    if not arquivo:
        raise ErroEvidencia('Escolha ou cole o print.')
    if arquivo.size > TAMANHO_MAXIMO:
        raise ErroEvidencia('O print passa de 15 MB. Envie uma imagem menor.')
    try:
        with Image.open(arquivo) as im:
            formato = im.format
            im.verify()
        ext, tipo = FORMATOS[formato]
    except Exception:  # noqa: BLE001 — qualquer coisa que não seja PNG, JPG ou WEBP inteiro
        raise ErroEvidencia('Envie uma imagem PNG, JPG ou WEBP.') from None
    arquivo.seek(0)
    digest = hashlib.sha256()
    for pedaco in arquivo.chunks():
        digest.update(pedaco)
    arquivo.seek(0)
    arquivo.name = f'print{ext}'
    return tipo, digest.hexdigest()


def enviar(pk, user, arquivo, observacao=''):
    tipo, sha = _ler_imagem(arquivo)
    with transaction.atomic():
        p = _travar(pk)
        if p.colaborador_id != user.pk:
            raise ErroEvidencia('Só a própria pessoa envia a evidência.')
        if not p.pode_enviar:
            raise ErroEvidencia(f'Esta evidência já está como "{p.get_status_display()}".')
        voltou = p.status == Pedido.REPROVADA
        e = Envio.objects.create(pedido=p, arquivo=arquivo, tipo=tipo, sha256=sha,
                                 observacao=' '.join((observacao or '').split())[:500])
        p.status = Pedido.EM_ANALISE
        p.save(update_fields=['status'])
    if voltou:           # primeiro envio não avisa um a um: o quadro e o número no menu já mostram
        for g in _quem_atende(p):
            _avisar(g, f'Novo print de {nome(user)}: {p.sistema}', 'A evidência reprovada foi enviada de novo.', p)
    return e


def miniatura(envio):
    """O print reduzido (JPG de até 480 px) para os quadradinhos, guardado por um dia. ``None``: grande demais para reduzir."""
    from django.core.cache import cache
    chave = f'evidencias-mini-{envio.pk}'
    dados = cache.get(chave)
    if dados is None:
        from PIL import Image
        with envio.arquivo.open('rb') as f, Image.open(f) as im:
            if im.width * im.height > PIXELS_MAXIMOS:
                return None
            im.draft('RGB', (960, 960))
            im.thumbnail((480, 480))
            saida = io.BytesIO()
            im.convert('RGB').save(saida, 'JPEG', quality=74)
        dados = saida.getvalue()
        cache.set(chave, dados, 86400)
    return dados


def repetido_de(envio):
    """Outro envio com o arquivo idêntico, para o gestor não aprovar print reaproveitado."""
    return (Envio.objects.filter(sha256=envio.sha256, pk__lt=envio.pk)
            .select_related('pedido__colaborador').order_by('-pk').first())


def _proximo_dia_util(dia):
    dia += timedelta(days=1)
    while dia.weekday() > 4:
        dia += timedelta(days=1)
    return dia


def avaliar(pk, envio_pk, gestor, aprovar, motivo=''):
    motivo = ' '.join((motivo or '').split())[:500]
    if not e_gestor(gestor):
        raise ErroEvidencia('Só o gestor das evidências avalia.')
    if not aprovar and not motivo:
        raise ErroEvidencia('Escreva o motivo da reprovação: é o que a pessoa vai ler.')
    agora = timezone.now()
    with transaction.atomic():
        p = _travar(pk)
        if p.colaborador_id == gestor.pk:
            raise ErroEvidencia('Você não avalia a sua própria evidência: outro gestor precisa avaliar.')
        if p.status in (Pedido.APROVADA, Pedido.REPROVADA, Pedido.DISPENSADA):
            raise ErroEvidencia(f'{nome(p.avaliado_por)} já deixou esta evidência como "{p.get_status_display()}".')
        e = p.ultimo_envio
        if not e:
            raise ErroEvidencia('A pessoa ainda não enviou o print.')
        if str(e.pk) != str(envio_pk):
            raise ErroEvidencia('Chegou um novo print enquanto você avaliava. Confira o mais recente.')
        p.status = Pedido.APROVADA if aprovar else Pedido.REPROVADA
        p.motivo, p.avaliado_por, p.avaliado_em = '' if aprovar else motivo, gestor, agora
        if not aprovar:
            p.gestor = gestor
            p.prazo = max(p.prazo, _proximo_dia_util(timezone.localdate()))
        p.save()
        e.decisao, e.motivo, e.avaliado_por, e.avaliado_em = p.status, p.motivo, gestor, agora
        e.save(update_fields=['decisao', 'motivo', 'avaliado_por', 'avaliado_em'])
        if not aprovar:
            Mensagem.objects.create(pedido=p, autor=gestor, texto=motivo)
    if aprovar:
        _avisar(p.colaborador, f'Evidência aprovada: {p.sistema}', 'Tudo certo com o print desta semana.', p)
    else:
        _avisar(p.colaborador, f'Evidência reprovada: {p.sistema}',
                f'Motivo: {motivo}. Envie um novo print até {p.prazo:%d/%m}; se tiver dúvida, responda no chat.', p)
    return p


def dispensar(pk, gestor, motivo):
    """Tira a cobrança (sistema fora do ar, pessoa afastada…)."""
    motivo = ' '.join((motivo or '').split())[:500]
    if not e_gestor(gestor):
        raise ErroEvidencia('Só o gestor das evidências dispensa.')
    if not motivo:
        raise ErroEvidencia('Escreva o motivo da dispensa.')
    with transaction.atomic():
        p = _travar(pk)
        if p.colaborador_id == gestor.pk:
            raise ErroEvidencia('Você não dispensa a sua própria evidência.')
        if p.status not in Pedido.ABERTOS:
            raise ErroEvidencia(f'{nome(p.avaliado_por)} já deixou esta evidência como "{p.get_status_display()}".')
        p.status, p.motivo, p.avaliado_por, p.avaliado_em = Pedido.DISPENSADA, motivo, gestor, timezone.now()
        p.save()
    _avisar(p.colaborador, f'Evidência dispensada: {p.sistema}', f'Você não precisa enviar este print. Motivo: {motivo}', p)
    return p


def _quem_atende(p):
    """Quem reprovou; se saiu da gestão, todos os gestores (ou o SUPERADMIN, se não houver nenhum)."""
    if p.gestor and p.gestor.is_active and e_gestor(p.gestor):
        return [p.gestor]
    User = get_user_model()
    gestores = list(User.objects.filter(pk__in=GestorEvidencias.objects.values('user'), is_active=True)
                    .exclude(pk=p.colaborador_id))
    return gestores or [u for u in User.objects.filter(is_active=True, hierarchy='SUPERADMIN')
                        if u.pk != p.colaborador_id]


def conversar(pk, autor, texto):
    texto = (texto or '').strip()[:2000]
    if not texto:
        raise ErroEvidencia('Escreva a mensagem.')
    with transaction.atomic():
        p = _travar(pk)
        if p.colaborador_id != autor.pk and not e_gestor(autor):
            raise ErroEvidencia('Esta conversa é entre o gestor e a pessoa.')
        if not p.chat_aberto:
            raise ErroEvidencia('O chat só fica aberto enquanto a evidência reprovada não é resolvida.')
        do_colaborador = p.colaborador_id == autor.pk
        # Um aviso por vez: enquanto o outro lado não abre a conversa, as próximas mensagens não avisam de novo.
        lado = p.mensagens.filter(lida_em=None)
        lado = lado.filter(autor_id=p.colaborador_id) if do_colaborador else lado.exclude(autor_id=p.colaborador_id)
        ja_avisado = lado.exists()
        m = Mensagem.objects.create(pedido=p, autor=autor, texto=texto)
    if not ja_avisado:
        for u in (_quem_atende(p) if do_colaborador else [p.colaborador]):
            _avisar(u, f'Mensagem de {nome(autor)}: {p.sistema}', texto[:300], p)
    return m


def esperando(user):
    """A fila de quem avalia: os prints em análise, do mais antigo para o mais novo, menos o da própria pessoa."""
    return (Pedido.objects.filter(status=Pedido.EM_ANALISE, colaborador__is_active=True)
            .exclude(colaborador=user).order_by('semana', 'id'))


def seguidas(pedidos, hoje):
    """Semanas seguidas em dia. ``pedidos`` vem do mais novo para o mais antigo.

    A semana conta quando tudo o que foi pedido nela está aprovado. O que ainda está no prazo, com o gestor ou foi
    dispensado não conta nem quebra; o que venceu sem envio quebra.
    """
    por_semana = defaultdict(list)
    for p in pedidos:
        por_semana[p.semana].append(p)
    n = 0
    for semana in sorted(por_semana, reverse=True):
        da_semana = por_semana[semana]
        if any(p.status in Pedido.A_ENVIAR and p.prazo < hoje for p in da_semana):
            break
        if all(p.status in (Pedido.APROVADA, Pedido.DISPENSADA) for p in da_semana):
            n += any(p.status == Pedido.APROVADA for p in da_semana)
    return n


def ler_conversa(p, user, desde=0):
    """Mensagens novas para a tela; as do outro lado ficam lidas."""
    if p.colaborador_id == user.pk:
        p.mensagens.filter(lida_em=None).exclude(autor_id=user.pk).update(lida_em=timezone.now())
    elif e_gestor(user):
        p.mensagens.filter(lida_em=None, autor_id=p.colaborador_id).update(lida_em=timezone.now())
    return [{'id': m.pk, 'texto': m.texto, 'autor': nome(m.autor), 'minha': m.autor_id == user.pk,
             'quando': timezone.localtime(m.criado_em).strftime('%d/%m %H:%M')}
            for m in p.mensagens.filter(pk__gt=desde).select_related('autor')]


def salvar_configuracao(dados, autor):
    """Só o SUPERADMIN. ``dados`` é o POST da tela."""
    from acess.models import SISTEMAS
    if not e_superadmin(autor):
        raise ErroEvidencia('Só o SUPERADMIN configura.')
    try:
        por_semana, sorteio, limite = (int(dados.get(k)) for k in ('por_semana', 'dia_sorteio', 'dia_limite'))
    except (TypeError, ValueError):
        raise ErroEvidencia('Confira os dias e a quantidade.') from None
    if not 1 <= por_semana <= len(SISTEMAS) or sorteio not in dict(DIAS) or limite not in dict(DIAS):
        raise ErroEvidencia('Confira os dias e a quantidade.')
    if limite < sorteio:
        raise ErroEvidencia('O prazo precisa ser no dia do sorteio ou depois dele.')
    sistemas = [s for s in SISTEMAS if s in dados.getlist('sistemas')]
    hierarquias = [h for h, _r in get_user_model()._meta.get_field('hierarchy').choices if h in dados.getlist('hierarquias')]
    if not sistemas or not hierarquias:
        raise ErroEvidencia('Marque pelo menos um sistema e um perfil de colaborador.')
    cfg = Configuracao.atual()
    cfg.ativo, cfg.por_semana, cfg.dia_sorteio, cfg.dia_limite = bool(dados.get('ativo')), por_semana, sorteio, limite
    cfg.sistemas, cfg.hierarquias, cfg.atualizado_por = sistemas, hierarquias, autor
    cfg.save()
    return cfg
