"""Modo livre: cada um entra quando quiser e responde no próprio ritmo.

Pedido: as lojas têm turnos diferentes (matinal de manhã e à tarde) e, no modo
ao vivo, o responsável tem de esperar todo mundo entrar para começar. No modo
livre ninguém espera ninguém:

- A sala abre na data/hora marcada e fica aberta até o responsável encerrar ou
  até a data/hora de fechamento (``Sala.fecha_em``, opcional). Vencido o prazo,
  a sala se encerra sozinha na primeira consulta (``fechar_se_venceu``) — e a
  varredura ``encerrar_vencidas`` acerta as listas.
- Cada pessoa anda sozinha pelas perguntas: a próxima só abre quando ela pede
  (``abrir_proxima``), e o tempo de cada pergunta conta de quando ela abriu
  (``Resposta.vista_em`` = o momento em que o servidor entregou a pergunta).
- Os pontos são os mesmos do ao vivo (``jogo.pontos_por``): acerto na hora vale
  1000, no último instante 500; erro e tempo esgotado valem zero.
- Ninguém vê a alternativa certa enquanto a sala está aberta — quem terminou
  poderia passar o gabarito para quem ainda vai jogar. Cada um sabe se acertou e
  quantos pontos fez; o gabarito aparece em "Meu resultado" depois que a sala
  fecha.
- O ranking da sala aparece para quem terminou e para quem conduz (com quem
  ainda está jogando marcado).

A sala sai de AGENDADA para PERGUNTA ("em andamento") quando a primeira pessoa
abre a primeira pergunta: a partir daí o quiz conta como jogado. ``pergunta_atual``
fica vazio — no modo livre não existe "a pergunta no ar" da sala.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, F
from django.utils import timezone

from . import jogo
from .jogo import FOLGA_DA_REDE, ErroJogo
from .models import Participante, Resposta, Sala

# A tela de quem está esperando ou já terminou consulta a sala devagar: nada ali
# muda a cada segundo, e o relógio da pergunta anda na própria tela.
CONSULTA_LENTA_MS = 6000


def _hora(momento):
    return timezone.localtime(momento).strftime('%d/%m/%Y às %H:%M') if momento else ''


# ---------------------------------------------------------------------------
# Abertura e fechamento da sala
# ---------------------------------------------------------------------------
def liberada(sala, momento=None):
    """Já passou da data/hora marcada?"""
    return (momento or jogo.agora()) >= sala.agendada_para


def venceu(sala, momento=None):
    return bool(sala.livre and sala.fecha_em and (momento or jogo.agora()) >= sala.fecha_em)


def fechar_se_venceu(sala, momento=None):
    """Sala livre aberta com o prazo de fechamento vencido vira ENCERRADA."""
    if not (sala.livre and sala.aberta and venceu(sala, momento)):
        return sala
    with transaction.atomic():
        travada = jogo._travar(sala)
        if travada.aberta:
            jogo._mudar(travada, fase=Sala.Fase.ENCERRADA, encerrada_em=travada.fecha_em)
    travada._perguntas = getattr(sala, '_perguntas', None)
    return travada


def encerrar_vencidas(momento=None):
    """Varredura: encerra as salas livres cujo prazo já passou (para as listas não mostrarem sala vencida)."""
    momento = momento or jogo.agora()
    return Sala.objects.filter(modo=Sala.Modo.LIVRE, fase__in=Sala.ABERTAS, fecha_em__isnull=False,
                               fecha_em__lte=momento).update(
        fase=Sala.Fase.ENCERRADA, encerrada_em=F('fecha_em'), versao=F('versao') + 1)


@transaction.atomic
def encerrar(sala):
    """O responsável fecha a sala: ninguém mais joga, e o que foi respondido vale."""
    sala = jogo._travar(sala)
    if sala.fase in (Sala.Fase.ENCERRADA, Sala.Fase.CANCELADA):
        return sala
    return jogo._mudar(sala, fase=Sala.Fase.ENCERRADA, encerrada_em=jogo.agora())


@transaction.atomic
def cancelar(sala):
    sala = jogo._travar(sala)
    if sala.fase != Sala.Fase.AGENDADA:
        raise ErroJogo('Alguém já jogou nesta sala: encerre em vez de cancelar.')
    return jogo._mudar(sala, fase=Sala.Fase.CANCELADA)


def _sem_conducao(sala):
    raise ErroJogo('No modo livre cada um joga no seu ritmo: não há pergunta para iniciar ou avançar. '
                   'Você só encerra a sala.')


PASSOS = {'iniciar': _sem_conducao, 'revelar': _sem_conducao, 'proxima': _sem_conducao,
          'encerrar': encerrar, 'cancelar': cancelar}


# ---------------------------------------------------------------------------
# Onde cada pessoa está
# ---------------------------------------------------------------------------
class Progresso:
    """Em que pergunta a pessoa está.

    - ``aberta``: (índice, resposta) da pergunta que ela abriu e ainda pode responder;
    - ``proxima``: índice da próxima pergunta, que ela ainda não abriu;
    - ``ultima``: (índice, resposta) da última que ela passou (respondida ou com o tempo esgotado);
    - ``fim``: passou por todas.
    """

    def __init__(self, sala, participante, momento=None):
        momento = momento or jogo.agora()
        perguntas = jogo.perguntas_da_sala(sala)
        respostas = {r.pergunta_id: r for r in Resposta.objects.filter(participante=participante)}
        self.total = len(perguntas)
        self.aberta = self.ultima = None
        self.proxima = None
        self.feitas = 0
        for indice, pergunta in enumerate(perguntas):
            resposta = respostas.get(pergunta.pk)
            if resposta is None:
                self.proxima = indice
                break
            if resposta.respondida_em is None and momento <= prazo(resposta, pergunta):
                self.aberta = (indice, resposta)
                break
            self.ultima = (indice, resposta)
            self.feitas += 1
        self.fim = self.aberta is None and self.proxima is None


def prazo(resposta, pergunta):
    """Até quando a resposta vale: o tempo da pergunta, contado de quando a pessoa a abriu, mais a folga."""
    return resposta.vista_em + timedelta(seconds=pergunta.tempo_limite) + FOLGA_DA_REDE


def _concluir(participante, momento):
    if participante.concluiu_em is None:
        Participante.objects.filter(pk=participante.pk, concluiu_em__isnull=True).update(concluiu_em=momento)
        participante.concluiu_em = momento


# ---------------------------------------------------------------------------
# Passos de quem joga
# ---------------------------------------------------------------------------
def _pode_jogar(sala, momento):
    sala = fechar_se_venceu(sala, momento)
    if sala.fase == Sala.Fase.CANCELADA:
        raise ErroJogo('Esta sala foi cancelada.')
    if not sala.aberta:
        raise ErroJogo('Esta sala já foi encerrada.')
    if not liberada(sala, momento):
        raise ErroJogo(f'A sala abre em {_hora(sala.agendada_para)}.')
    return sala


def abrir_proxima(sala, participante, momento=None):
    """Abre a próxima pergunta desta pessoa: o relógio dela começa agora.

    Pedir de novo com uma pergunta já aberta não abre outra (clique duplo,
    tela recarregada): devolve a mesma.
    """
    momento = momento or jogo.agora()
    sala = _pode_jogar(sala, momento)
    jogo.marcar_presenca(participante, momento)
    progresso = Progresso(sala, participante, momento)
    if progresso.fim:
        _concluir(participante, momento)
        return sala
    if progresso.aberta is None:
        pergunta = jogo.perguntas_da_sala(sala)[progresso.proxima]
        Resposta.objects.get_or_create(participante=participante, pergunta=pergunta,
                                       defaults={'vista_em': momento})
    if sala.fase == Sala.Fase.AGENDADA:
        # A primeira pessoa a jogar põe a sala "em andamento" (e o quiz conta como jogado).
        with transaction.atomic():
            travada = jogo._travar(sala)
            if travada.fase == Sala.Fase.AGENDADA:
                jogo._mudar(travada, fase=Sala.Fase.PERGUNTA, iniciada_em=momento)
        travada._perguntas = getattr(sala, '_perguntas', None)
        sala = travada
    return sala


def responder(sala, participante, indice, alternativa_id, momento=None):
    """Registra a resposta da pergunta que a pessoa tem aberta. ErroJogo quando não vale."""
    momento = momento or jogo.agora()
    sala = _pode_jogar(sala, momento)
    perguntas = jogo.perguntas_da_sala(sala)
    if not 0 <= (indice if indice is not None else -1) < len(perguntas):
        raise ErroJogo('Esta pergunta não existe.')
    pergunta = perguntas[indice]
    alternativa = next((a for a in pergunta.alternativas.all() if a.pk == alternativa_id), None)
    if alternativa is None:
        raise ErroJogo('Escolha uma das alternativas da pergunta.')
    with transaction.atomic():
        resposta = (Resposta.objects.select_for_update()
                    .filter(participante=participante, pergunta=pergunta).first())
        if resposta is None:
            raise ErroJogo('Abra a pergunta antes de responder.')
        if resposta.respondida_em:
            raise ErroJogo('Você já respondeu esta pergunta.')
        if momento > prazo(resposta, pergunta):
            raise ErroJogo('O tempo desta pergunta acabou.')
        tempo_ms = int(max(0.0, min((momento - resposta.vista_em).total_seconds(),
                                    float(pergunta.tempo_limite))) * 1000)
        resposta.alternativa = alternativa
        resposta.respondida_em = momento
        resposta.tempo_ms = tempo_ms
        resposta.correta = alternativa.correta
        resposta.pontos = jogo.pontos_por(alternativa.correta, tempo_ms, pergunta.tempo_limite)
        resposta.save(update_fields=['alternativa', 'respondida_em', 'tempo_ms', 'correta', 'pontos'])
        Participante.objects.filter(pk=participante.pk).update(
            pontos=F('pontos') + resposta.pontos,
            acertos=F('acertos') + (1 if resposta.correta else 0),
            erros=F('erros') + (0 if resposta.correta else 1),
            tempo_acertos_ms=F('tempo_acertos_ms') + (tempo_ms if resposta.correta else 0),
            entrou_em=F('entrou_em') if participante.entrou_em else momento)
        if indice + 1 >= len(perguntas):
            _concluir(participante, momento)
    return resposta


# ---------------------------------------------------------------------------
# O que cada tela recebe
# ---------------------------------------------------------------------------
def _placar(sala):
    return [{'pk': p.pk, 'nome': p.nome, 'pontos': p.pontos, 'posicao': p.posicao, 'acertos': p.acertos,
             'erros': p.erros, 'terminou': bool(p.concluiu_em)} for p in jogo.ranking(sala)]


def _base(sala, momento):
    dados = jogo._base(sala, momento)
    dados.update({'modo': sala.modo, 'fecha_em': _hora(sala.fecha_em), 'liberada': liberada(sala, momento),
                  'consultar_ms': CONSULTA_LENTA_MS})
    return dados


def _pessoa(item, eu=None):
    return {'nome': item['nome'], 'pontos': item['pontos'], 'posicao': item['posicao'],
            'terminou': item['terminou'], 'eu': item['pk'] == eu}


def estado_participante(sala, participante, momento=None):
    momento = momento or jogo.agora()
    sala = fechar_se_venceu(sala, momento)
    if sala.aberta:
        jogo.marcar_presenca(participante, momento)
    dados = _base(sala, momento)
    if sala.fase == Sala.Fase.CANCELADA:
        return dados
    if sala.encerrada:
        placar = _placar(sala)
        eu = next((p for p in placar if p['pk'] == participante.pk), None)
        dados.update({'etapa': 'ENCERRADA', 'pontos_total': eu['pontos'] if eu else 0,
                      'posicao': eu['posicao'] if eu else None, 'presentes': len(placar),
                      'acertos': eu['acertos'] if eu else 0, 'erros': eu['erros'] if eu else 0,
                      'podio': [_pessoa(p) for p in placar[:3]]})
        return dados
    if not dados['liberada']:
        dados.update({'etapa': 'AGUARDANDO', 'abre_em': _hora(sala.agendada_para),
                      'abre_em_ms': max(0, int((sala.agendada_para - momento).total_seconds() * 1000))})
        return dados
    progresso = Progresso(sala, participante, momento)
    perguntas = jogo.perguntas_da_sala(sala)
    dados['feitas'] = progresso.feitas
    if progresso.aberta is not None:
        indice, resposta = progresso.aberta
        pergunta = perguntas[indice]
        fim = resposta.vista_em + timedelta(seconds=pergunta.tempo_limite)
        dados.update({'etapa': 'PERGUNTA', 'indice': indice, 'enunciado': pergunta.enunciado,
                      'tempo_limite': pergunta.tempo_limite,
                      'restante_ms': max(0, int((fim - momento).total_seconds() * 1000)),
                      'alternativas': jogo._alternativas(pergunta), 'respondida': False})
        return dados
    if progresso.fim:
        _concluir(participante, momento)
        placar = _placar(sala)
        eu = next((p for p in placar if p['pk'] == participante.pk), None)
        dados.update({'etapa': 'FIM', 'pontos_total': eu['pontos'] if eu else 0,
                      'posicao': eu['posicao'] if eu else None, 'presentes': len(placar),
                      'acertos': eu['acertos'] if eu else 0, 'erros': eu['erros'] if eu else 0,
                      'ranking': [_pessoa(p, participante.pk) for p in placar],
                      'jogando': sum(1 for p in placar if not p['terminou'])})
        if progresso.ultima is not None:
            _, resposta = progresso.ultima
            dados['minha'] = {'respondida': resposta.respondida_em is not None, 'correta': resposta.correta,
                              'pontos': resposta.pontos}
        return dados
    if progresso.ultima is None:
        dados.update({'etapa': 'INICIO', 'proxima': 0})
        return dados
    indice, resposta = progresso.ultima
    participante.refresh_from_db(fields=['pontos'])
    dados.update({'etapa': 'FEEDBACK', 'indice': indice, 'proxima': progresso.proxima,
                  'enunciado': perguntas[indice].enunciado,
                  'minha': {'respondida': resposta.respondida_em is not None, 'correta': resposta.correta,
                            'pontos': resposta.pontos},
                  'pontos_total': participante.pontos})
    return dados


def estado_responsavel(sala, momento=None):
    momento = momento or jogo.agora()
    sala = fechar_se_venceu(sala, momento)
    dados = _base(sala, momento)
    total = dados['total_perguntas']
    pessoas = list(sala.participantes.select_related('user').order_by('user__first_name', 'user__last_name'))
    respondidas = dict(Resposta.objects.filter(participante__sala=sala, respondida_em__isnull=False)
                       .values_list('participante_id').annotate(n=Count('id')).values_list('participante_id', 'n'))
    abertas = dict(Resposta.objects.filter(participante__sala=sala).values_list('participante_id')
                   .annotate(n=Count('id')).values_list('participante_id', 'n'))
    placar = _placar(sala)
    dados.update({
        'convidados': len(pessoas),
        'presentes': sum(1 for p in pessoas if p.entrou_em),
        'terminaram': sum(1 for p in pessoas if p.concluiu_em),
        'jogando': sum(1 for p in pessoas if p.entrou_em and abertas.get(p.pk) and not p.concluiu_em),
        'pessoas': [{'nome': p.nome, 'entrou': bool(p.entrou_em), 'terminou': bool(p.concluiu_em),
                     'online': bool(p.visto_em and momento - p.visto_em < jogo.ONLINE_POR),
                     'respondidas': respondidas.get(p.pk, 0), 'vistas': abertas.get(p.pk, 0),
                     'pontos': p.pontos, 'total': total} for p in pessoas],
        'ranking': [_pessoa(p) for p in placar],
    })
    if sala.encerrada:
        dados['podio'] = [_pessoa(p) for p in placar[:3]]
    return dados


def concluiu_ou_encerrou(sala, participante):
    """Já pode ver o próprio resultado (e o ranking)?"""
    return sala.encerrada or bool(participante.concluiu_em)


def gabarito_liberado(sala):
    """A alternativa certa só aparece depois que a sala livre fecha."""
    return not sala.livre or sala.encerrada

