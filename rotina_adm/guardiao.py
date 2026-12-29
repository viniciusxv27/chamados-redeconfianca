"""Missão Guardião (26/11/2026): a gamificação do ADM de loja (o "Guardião") dentro da Rotina ADM.

Regras do **Ciclo 1** (dez/2026 a mar/2027), do "Missao Guardiao.pptx": ciclo mensal, 11 missões em 3 pilares, até
100 pontos. Os meses anteriores a dezembro/2026 seguem com as 9 missões e os pesos de então
(``MISSOES_ATE_NOV_2026``), para o histórico não mudar.

PREVENIR (20)
  1. Vini Renova e Renova SAP (5): vendas com Renova no SAP (/sap/renova/, ``VendaRenova``) da loja no mês que têm
     chamado (ou foram dispensadas). Proporcional; sem operação no mês = 5.
  2. CheckLojas Mensal (5): a loja registra aqui que fez o CheckLojas do mês (``LancamentoGuardiao``).
     Prazo: o último dia do mês. Feito = 5; senão 0.
  3. Ideias de Melhoria e Boas Práticas (5): ideias do Inovar (Impulso) que a pessoa assinou (autora ou
     participante), criadas no mês e APROVADAS. 3 ou mais = 5; menos = 0.
  4. Desenvolvimento e Capacitação (5): cursos (/cursos/) que alcançam a pessoa com prazo no mês — Curso Foco do mês
     (se ela está no escopo dos cursos) e capacitação atribuída a ela. Todos com comprovante enviado até o
     prazo (e não recusado) = 5. Sem curso no ciclo = 5 (nada a cumprir).

PROTEGER (40)
  5. Contagem LVUT e EXPO (20): 4 categorias × 4 contagens no mês (``ContagemEstoque``). O mês vira 4 janelas
     (1–7, 8–14, 15–21, 22–fim); cada categoria contada dentro da janela vale 1,25. Com divergência fica
     bloqueada até a loja regularizar (até o fim do ciclo); fora da janela ou sem contagem = 0.
     Em dezembro/2026 só vale a última janela (22–31), com 5 pontos por categoria (``LVUT_SO_A_ULTIMA``).
  6. Recuperação LVUT e EXPO (10): 10 × divergências regularizadas até o fim do mês ÷ divergências encontradas.
     Sem divergência = 10. (Até nov/2026: 10 × (1 − divergências em aberto ÷ itens contados).)
  7. Proteção Fiscal (10): vendas "Sem NF" da Visão SAP da loja com venda no mês que saíram do SAP ou foram
     dadas como resolvidas até o fim do ciclo (a marcada como resolvida que o SAP releu e continua lá não
     vale). Proporcional; sem pendência no mês = 10.

GARANTIR (40)
  8. Gestão da Agenda Semanal (10): itens do check-list diário da loja feitos até o horário + atividades da
     Rotina Gerencial da pessoa concluídas no próprio dia + demandas que outra pessoa atribuiu a ela na Agenda de
     Missões cumpridas até o prazo ÷ previstos. O dia de hoje só entra no que já foi feito (não perde ponto pelo que
     ainda dá tempo). A missão que o próprio Guardião inclui não soma.
  9. Segurança de Estoque (10): quem gere lança o resultado da contagem mensal do estoque total. Chips ≥ 95% **e**
     demais categorias (consolidado) ≥ 80% = 10; faltou um dos dois, ou a contagem = 0.
 10. Organização de Loja (10): fotos da loja e do estoque enviadas dentro do mês (``EvidenciaGuardiao``). Com as duas
     e nenhuma delas só com fotos reprovadas = 10; incompleto, fora do prazo ou não enviado = 0.
 11. Assiduidade do Guardião (10): 10 × dias elegíveis cumpridos ÷ dias elegíveis (``guardiao_ponto``). A pontualidade
     saiu da conta em 29/12/2026, a pedido. Proposta ainda sujeita a RH, DP e Jurídico.

Proporcional é linear (90% de 10 = 9), com duas casas. Níveis pelo total: 0 a menos de 85 Avançada, 85 a menos de
100 Cumprida, 100 Excelência. Os pontos não acumulam entre meses; o mês passado se consulta recalculando
(``?mes=AAAA-MM``) até ser homologado — aí vale o que ficou guardado em ``FechamentoGuardiao``.

O Guardião é a pessoa com a Rotina ADM liberada e setor principal de loja (a loja é ``user.sector``).
"""
import logging
from collections import defaultdict
from datetime import date, timedelta

from django.core.cache import cache
from django.db.models import Count, F, Q
from django.utils import timezone

from . import ranking, servicos

logger = logging.getLogger(__name__)

PILARES = (
    ('PREVENIR', 'Prevenir', 20, 'Agir antes que o problema aconteça.'),
    ('PROTEGER', 'Proteger', 40, 'Cuidar daquilo que construímos.'),
    ('GARANTIR', 'Garantir', 40, 'Transformar atitude em excelência.'),
)
# (chave, número, pilar, nome, descrição curta, máximo, ícone)
MISSOES = (
    ('renova', 1, 'PREVENIR', 'Vini Renova e Renova SAP', 'Operações Renova com os registros correspondentes', 5, 'fa-recycle'),
    ('checklojas', 2, 'PREVENIR', 'CheckLojas Mensal', 'Uma avaliação preventiva por mês', 5, 'fa-clipboard-check'),
    ('melhoria', 3, 'PREVENIR', 'Ideias de Melhoria e Boas Práticas', 'Três contribuições validadas no mês', 5, 'fa-lightbulb'),
    ('evolucao', 4, 'PREVENIR', 'Desenvolvimento e Capacitação', 'Cursos obrigatórios do mês concluídos no prazo', 5, 'fa-graduation-cap'),
    ('lvut', 5, 'PROTEGER', 'Contagem LVUT e EXPO', 'Quatro categorias, quatro contagens no mês', 20, 'fa-boxes'),
    ('recuperacao', 6, 'PROTEGER', 'Recuperação LVUT e EXPO', 'Divergências regularizadas no prazo', 10, 'fa-sync-alt'),
    ('fiscal', 7, 'PROTEGER', 'Proteção Fiscal', 'Pendências fiscais regularizadas no prazo', 10, 'fa-file-invoice'),
    ('agenda', 8, 'GARANTIR', 'Gestão da Agenda Semanal', 'Atividades realizadas e registradas no prazo', 10, 'fa-calendar-check'),
    ('estoque_total', 9, 'GARANTIR', 'Segurança de Estoque', 'Chips 95% e demais categorias 80% na contagem mensal', 10, 'fa-lock'),
    ('organizacao', 10, 'GARANTIR', 'Organização de Loja', 'Fotos da loja e do estoque organizados', 10, 'fa-store'),
    ('assiduidade', 11, 'GARANTIR', 'Assiduidade do Guardião', 'Presença nos dias de trabalho do mês', 10, 'fa-user-clock'),
)
# As missões e os pesos que valeram até novembro/2026 (antes do Ciclo 1).
MISSOES_ATE_NOV_2026 = (
    ('renova', 1, 'PREVENIR', 'Renova — Conformidade SAP', 'Operações Renova com chamado no SAP', 5, 'fa-recycle'),
    ('checklojas', 2, 'PREVENIR', 'CheckLojas Mensal', 'Checklist mensal concluído no prazo', 5, 'fa-clipboard-check'),
    ('melhoria', 3, 'PREVENIR', 'Melhoria Contínua e Boas Práticas', 'Contribuições validadas no ciclo', 5, 'fa-lightbulb'),
    ('evolucao', 4, 'PREVENIR', 'Evolução do Guardião', 'Curso atribuído concluído no prazo', 5, 'fa-graduation-cap'),
    ('lvut', 5, 'PROTEGER', 'Contagem LVUT', 'Quatro pilares de contagem no detalhe', 20, 'fa-boxes'),
    ('recuperacao', 6, 'PROTEGER', 'Protocolo de Recuperação LVUT', 'Divergências regularizadas no prazo', 10, 'fa-sync-alt'),
    ('fiscal', 7, 'PROTEGER', 'Proteção Fiscal', 'Pendências fiscais regularizadas no prazo', 10, 'fa-file-invoice'),
    ('agenda', 8, 'GARANTIR', 'Gestão da Agenda Semanal', 'Atividades elegíveis concluídas no prazo', 20, 'fa-calendar-check'),
    ('estoque_total', 9, 'GARANTIR', 'Segurança e Confiabilidade do Estoque Total', 'Conformidade do inventário mensal', 20, 'fa-warehouse'),
)
NIVEIS = (
    # 16/12/2026 (projeto final): Avançada de 0 a menos de 85, Cumprida de 85 a menos de 100, Excelência só com 100.
    (0, 'Missão Avançada', 'avancada', 'fa-chart-line'),
    (85, 'Missão Cumprida', 'cumprida', 'fa-check-circle'),
    (100, 'Missão de Excelência', 'excelencia', 'fa-star'),
)
LVUT_POR_CONTAGEM = 1.25
ESTOQUE_TOTAL_MINIMO = 80        # consolidado das demais categorias
ESTOQUE_CHIPS_MINIMO = 95        # chips (Ciclo 1 em diante)
MELHORIA_MINIMO = 3
# Primeiro mês das regras novas e os ciclos de bonificação: (número, primeiro mês, último mês).
CICLO_1 = date(2026, 12, 1)
CICLOS = ((1, CICLO_1, date(2027, 3, 1)),)
# Bonificação do ciclo sobre o salário, por nível. O portal só mostra: não calcula nem paga.
BONIFICACAO = {'avancada': 'Sem bonificação', 'cumprida': '25% do salário', 'excelencia': '50% do salário'}
# Top 3 do mês (Conexão ADM): precisa de 85 pontos. As Confianças não são creditadas sozinhas.
DESTAQUE_MINIMO = 85
PREMIOS = ({'confiancas': 300, 'extra': 'Broche de Destaque'}, {'confiancas': 200, 'extra': ''},
           {'confiancas': 100, 'extra': ''})
JANELAS = ((1, 7), (8, 14), (15, 21), (22, 31))
# Meses em que só vale a última contagem (29/12/2026: "a desse mês em específico só vai valer a última"). Os 20 pontos
# ficam nela, 5 por categoria; as janelas de antes não aparecem nem tiram ponto. A Recuperação segue com o mês inteiro.
LVUT_SO_A_ULTIMA = frozenset({date(2026, 12, 1)})
MESES = ranking.MESES


def fmt(n):
    """12.5 → '12,5'; 6.666 → '6,67'; 20.0 → '20' (como o print)."""
    if n is None:
        return '—'
    texto = f'{round(float(n), 2):.2f}'.rstrip('0').rstrip('.')
    return texto.replace('.', ',')


def ciclo_novo(inicio):
    """O mês segue as regras do Ciclo 1 (dez/2026 em diante)?"""
    return inicio >= CICLO_1


def missoes_do_mes(inicio):
    return MISSOES if ciclo_novo(inicio) else MISSOES_ATE_NOV_2026


def proporcional(maximo, feitos, total):
    if not total:
        return 0.0
    return round(maximo * min(feitos, total) / total, 2)


def nivel(total):
    atual = NIVEIS[0]
    for n in NIVEIS:
        if total >= n[0] - 1e-9:
            atual = n
    return {'minimo': atual[0], 'nome': atual[1], 'classe': atual[2], 'icone': atual[3]}


def faixas(total):
    """As faixas da Jornada de Conquista (NIVEIS) com a situação de quem tem ``total`` pontos no ciclo.

    Cada faixa: numero, minimo, ate (o mínimo da seguinte − 1 ou 100), nome, classe, icone e
    estado = 'alcancada' | 'atual' | 'futura'. ``proxima`` é a faixa seguinte (None na última) e
    ``falta`` quantos pontos faltam para ela; ``pct_na_faixa`` mostra o avanço dentro da atual.
    """
    atual = nivel(total)
    lista = []
    for i, (minimo, nome, classe, icone) in enumerate(NIVEIS):
        seguinte = NIVEIS[i + 1][0] if i + 1 < len(NIVEIS) else None
        estado = 'atual' if minimo == atual['minimo'] else ('alcancada' if minimo < atual['minimo'] else 'futura')
        lista.append({'numero': i + 1, 'minimo': minimo, 'ate': (seguinte - 1) if seguinte is not None else 100,
                      'nome': nome, 'classe': classe, 'icone': icone, 'estado': estado, 'ultima': seguinte is None})
    i_atual = next(i for i, f in enumerate(lista) if f['estado'] == 'atual')
    proxima = lista[i_atual + 1] if i_atual + 1 < len(lista) else None
    falta = max(proxima['minimo'] - total, 0) if proxima else 0
    if proxima:
        largura = proxima['minimo'] - lista[i_atual]['minimo']
        pct = round(min(max((total - lista[i_atual]['minimo']) * 100 / largura, 0), 100), 1) if largura else 100
    else:
        pct = 100
    return {'lista': lista, 'atual': lista[i_atual], 'proxima': proxima, 'falta': falta, 'falta_txt': fmt(falta),
            'pct_na_faixa': pct, 'total_txt': fmt(total), 'pct_total': round(min(max(total, 0), 100), 1)}


def periodo(mes_texto=None, hoje=None):
    """(início, fim, hoje) do ciclo. ``mes_texto`` 'AAAA-MM'; inválido ou futuro = o mês de hoje."""
    hoje = hoje or timezone.localdate()
    inicio, fim, _ate = ranking.periodo(mes_texto, hoje)
    return inicio, fim, hoje


def janelas(inicio, fim):
    """As 4 janelas de contagem LVUT do mês: [(n, de, até)]."""
    return [(n, inicio.replace(day=a), min(inicio.replace(day=min(b, fim.day)), fim))
            for n, (a, b) in enumerate(JANELAS, start=1)]


def janelas_que_valem(inicio, fim):
    js = janelas(inicio, fim)
    return js[-1:] if inicio in LVUT_SO_A_ULTIMA else js


def por_contagem(inicio):
    """Quanto vale cada contagem LVUT do mês."""
    return LVUT_POR_CONTAGEM * len(JANELAS) if inicio in LVUT_SO_A_ULTIMA else LVUT_POR_CONTAGEM


def por_contagem_txt(inicio):
    valor = por_contagem(inicio)
    return f'{fmt(valor)} ponto{"s" if valor >= 2 else ""}'


def _dia(dt):
    return timezone.localtime(dt).date() if dt else None


# ── Os dados do ciclo. Para uma pessoa, cada coisa se busca na hora; o ranking chama ``preparar``
#    com todos os Guardiões e cada busca vira uma consulta só para todo mundo (≈12 no total). ──
class Base:
    def __init__(self, inicio, fim, hoje):
        self.inicio, self.fim, self.hoje = inicio, fim, hoje
        self.ate = min(fim, hoje)
        self._pdvs = None
        self._corte = False
        self._cfg_cursos = None
        self._lancamentos = None
        self._focos = None
        self._evidencias = None
        self._lote = None

    @property
    def novo(self):
        return ciclo_novo(self.inicio)

    @property
    def ate_ontem(self):
        return min(self.fim, self.hoje - timedelta(days=1))

    def maximo(self, chave):
        return next(m[5] for m in missoes_do_mes(self.inicio) if m[0] == chave)

    @property
    def aberto(self):
        return self.hoje <= self.fim

    # Visão SAP
    def _mapa_pdvs(self):
        from auditoria_sap.models import LinhaAuditoria
        from auditoria_sap.permissions import normalizar_loja
        if self._pdvs is None:
            self._pdvs = defaultdict(list)
            for p in LinhaAuditoria.objects.exclude(pdv='').order_by().values_list('pdv', flat=True).distinct():
                self._pdvs[normalizar_loja(p)].append(p)
        return self._pdvs

    def pdvs(self, loja):
        """PDVs do SAP que casam com a loja (mesma normalização da Visão SAP); None se a Visão SAP está fora."""
        try:
            from auditoria_sap.permissions import normalizar_loja
            return self._mapa_pdvs().get(normalizar_loja(loja.name), [])
        except Exception:  # noqa: BLE001
            logger.warning('Missão Guardião: PDVs do SAP fora', exc_info=True)
            return None

    def corte(self):
        if self._corte is False:
            try:
                from auditoria_sap.models import inicio_da_ultima_leitura
                self._corte = inicio_da_ultima_leitura()
            except Exception:  # noqa: BLE001
                self._corte = None
        return self._corte

    def _q_fiscal(self, pdvs):
        from auditoria_sap.models import LinhaAuditoria, q_da_tela, q_valor_desprezivel
        return (LinhaAuditoria.objects.filter(q_da_tela('sem_nf'), pdv__in=list(pdvs),
                                              data_venda__range=(self.inicio, self.fim))
                .exclude(q_valor_desprezivel()))

    def linhas_fiscais(self, loja, pdvs):
        campos = ('ativa', 'sumiu_em', 'resolvida', 'resolvida_em')
        if self._lote is not None and 'fiscal' in self._lote:
            return [l[1:] for p in pdvs for l in self._lote['fiscal'].get(p, [])]
        return list(self._q_fiscal(pdvs).values_list(*campos))

    def renova(self, loja):
        from auditoria_sap.models import VendaRenova
        if self._lote is not None and 'renova' in self._lote:
            return self._lote['renova'].get(loja.id, [])
        return list(VendaRenova.objects.filter(setor=loja, ativa=True, data_fatura__range=(self.inicio, self.fim))
                    .values_list('chamado_id', 'dispensada'))

    # Rotina ADM
    def lancamento(self, loja, missao):
        from .models import LancamentoGuardiao
        if self._lancamentos is None:
            self._lancamentos = {(l.loja_id, l.missao): l for l in
                                 LancamentoGuardiao.objects.filter(competencia=self.inicio).select_related('lancado_por')}
        return self._lancamentos.get((loja.id, missao))

    def _q_contagens(self):
        """Contagens do mês, com quantas divergências de cada uma já foram resolvidas (item a item) até o fim dele."""
        from .models import ContagemEstoque
        return (ContagemEstoque.objects.filter(data__range=(self.inicio, self.fim))
                .annotate(itens_ok=Count('itens_divergentes',
                                         filter=Q(itens_divergentes__resolvida_em__date__lte=self.fim)))
                .select_related('feito_por', 'regularizada_por').order_by('data', 'feito_em'))

    def contagens(self, loja):
        if self._lote is not None:
            return self._lote['contagens'].get(loja.id, [])
        return list(self._q_contagens().filter(loja=loja))

    def evidencias(self, loja):
        """Fotos da Organização de Loja enviadas no mês."""
        from .models import EvidenciaGuardiao
        if self._evidencias is None:
            self._evidencias = defaultdict(list)
            for e in (EvidenciaGuardiao.objects.filter(competencia=self.inicio)
                      .select_related('enviada_por', 'avaliada_por')):
                self._evidencias[e.loja_id].append(e)
        return self._evidencias.get(loja.id, [])

    def demandas(self, pessoa):
        """[(prazo, dia em que cumpriu ou None)] das missões que OUTRA pessoa atribuiu, com prazo no mês."""
        if self._lote is not None:
            return self._lote['demandas'].get(pessoa.id, [])
        return [d[1:] for d in self._q_demandas([pessoa.id])]

    def _q_demandas(self, pids):
        from .models import MissaoAgenda
        return [(quem, prazo, _dia(feita)) for quem, prazo, feita in
                MissaoAgenda.objects.filter(pessoa_id__in=pids, prazo__range=(self.inicio, self.fim),
                                            criado_por__isnull=False).exclude(criado_por=F('pessoa'))
                .values_list('pessoa_id', 'prazo', 'cumprida_em')]

    def ponto(self, pessoa):
        """A conta dos dias de ponto da pessoa no mês, até ontem (``guardiao_ponto.contar``)."""
        from . import guardiao_ponto
        if self._lote is not None and 'ponto' in self._lote:
            return self._lote['ponto'][pessoa.id]
        return guardiao_ponto.contar([pessoa], self.inicio, self.ate_ontem)[pessoa.id]

    def checklist(self, loja):
        """(Previstos, [(item, horário, dia, feito_em)]) do check-list da loja no ciclo, até hoje."""
        from .models import MarcacaoChecklist
        if self._lote is not None:
            return self._lote['previstos'], self._lote['marcacoes'].get(loja.id, [])
        marc = list(MarcacaoChecklist.objects.filter(item__loja=loja, data__range=(self.inicio, self.ate))
                    .values_list('item_id', 'item__horario', 'data', 'feito_em'))
        return ranking.Previstos({loja.id}), marc

    def rotina(self, pessoa):
        """(rotina ou None, atividades, {(atividade, dia): dia em que foi concluída})."""
        from rotina.models import ConclusaoAtividade, RotinaGerencial
        if self._lote is not None:
            return self._lote['rotinas'].get(pessoa.id, (None, [], {}))
        rotina = RotinaGerencial.objects.filter(user=pessoa, ativa=True).first()
        if rotina is None:
            return None, [], {}
        concl = {(a, d): _dia(c) for a, d, c in ConclusaoAtividade.objects.filter(
            atividade__rotina=rotina, data__range=(self.inicio, self.ate)).values_list('atividade_id', 'data', 'criado_em')}
        return rotina, list(rotina.atividades.all()), concl

    # Impulso (Inovar)
    def ideias(self, pessoa):
        from impulso.models import Ideia
        if self._lote is not None and 'ideias' in self._lote:
            return self._lote['ideias'].get(pessoa.id, [])
        # Pelo id: o distinct só do status juntaria duas ideias gravadas no mesmo instante.
        return [status for _pk, status in Ideia.objects.filter(
            Q(autor=pessoa) | Q(participantes=pessoa), criado_em__date__gte=self.inicio,
            criado_em__date__lte=self.fim).distinct().values_list('pk', 'status')]

    # Cursos
    def cfg_cursos(self):
        if self._cfg_cursos is None:
            from cursos.models import ConfiguracaoCursos
            self._cfg_cursos = ConfiguracaoCursos.get()
        return self._cfg_cursos

    def focos(self):
        from cursos.models import Curso
        if self._focos is None:
            self._focos = list(Curso.objects.filter(publicado=True, tipo=Curso.FOCO, competencia=self.inicio))
        return self._focos

    def capacitacoes(self, pessoa):
        from cursos.models import Curso
        if self._lote is not None and 'capacitacoes' in self._lote:
            return self._lote['capacitacoes'].get(pessoa.id, [])
        return list(Curso.objects.filter(publicado=True, tipo=Curso.CAPACITACAO, atribuicoes__colaborador=pessoa,
                                         prazo__range=(self.inicio, self.fim)).distinct())

    def comprovantes(self, pessoa, cursos):
        from cursos.models import Comprovante
        if self._lote is not None and 'comprovantes' in self._lote:
            return [c for c in self._lote['comprovantes'].get(pessoa.id, []) if c.curso_id in {x.id for x in cursos}]
        return list(Comprovante.objects.filter(curso__in=cursos, colaborador=pessoa).only('curso_id', 'status', 'enviado_em'))

    def preparar(self, pessoas):
        """Busca de uma vez o que o cálculo de várias pessoas vai pedir (ranking)."""
        from cursos.models import AtribuicaoCurso, Comprovante, Curso
        from rotina.models import AtividadeRotina, ConclusaoAtividade, RotinaGerencial

        from .models import MarcacaoChecklist
        pids = [p.id for p in pessoas]
        lojas = {l.id for p in pessoas for l in servicos.lojas_da_pessoa(p)}
        lote = {'contagens': defaultdict(list), 'marcacoes': defaultdict(list), 'rotinas': {},
                'demandas': defaultdict(list)}
        for c in self._q_contagens().filter(loja_id__in=lojas):
            lote['contagens'][c.loja_id].append(c)
        if self.novo:
            for quem, prazo, feita in self._q_demandas(pids):
                lote['demandas'][quem].append((prazo, feita))
            try:
                from . import guardiao_ponto
                lote['ponto'] = guardiao_ponto.contar(pessoas, self.inicio, self.ate_ontem)
            except Exception:  # noqa: BLE001 — cada um busca o seu e mostra o aviso
                logger.warning('Missão Guardião: ponto fora do ranking', exc_info=True)
        lote['previstos'] = ranking.Previstos(lojas)
        for loja_id, *resto in (MarcacaoChecklist.objects.filter(item__loja_id__in=lojas, data__range=(self.inicio, self.ate))
                                .values_list('item__loja_id', 'item_id', 'item__horario', 'data', 'feito_em')):
            lote['marcacoes'][loja_id].append(tuple(resto))
        rotinas = {r.id: r for r in RotinaGerencial.objects.filter(user_id__in=pids, ativa=True)}
        ativs = defaultdict(list)
        for a in AtividadeRotina.objects.filter(rotina_id__in=list(rotinas)):
            ativs[a.rotina_id].append(a)
        concl = defaultdict(dict)
        for rot, a, d, c in ConclusaoAtividade.objects.filter(atividade__rotina_id__in=list(rotinas),
                                                              data__range=(self.inicio, self.ate)) \
                .values_list('atividade__rotina_id', 'atividade_id', 'data', 'criado_em'):
            concl[rot][(a, d)] = _dia(c)
        for r in rotinas.values():
            lote['rotinas'][r.user_id] = (r, ativs.get(r.id, []), concl.get(r.id, {}))
        try:
            from auditoria_sap.models import VendaRenova
            renova = defaultdict(list)
            for setor, chamado, dispensada in (VendaRenova.objects.filter(setor_id__in=lojas, ativa=True,
                                                                          data_fatura__range=(self.inicio, self.fim))
                                               .values_list('setor_id', 'chamado_id', 'dispensada')):
                renova[setor].append((chamado, dispensada))
            lote['renova'] = renova
        except Exception:  # noqa: BLE001 — cada missão busca sozinha e mostra o aviso
            pass
        try:
            todos = [pdv for lista in self._mapa_pdvs().values() for pdv in lista]
            fiscal = defaultdict(list)
            for linha in self._q_fiscal(todos).values_list('pdv', 'ativa', 'sumiu_em', 'resolvida', 'resolvida_em'):
                fiscal[linha[0]].append(linha)
            lote['fiscal'] = fiscal
        except Exception:  # noqa: BLE001
            pass
        try:
            from impulso.models import Ideia
            ideias = defaultdict(list)
            base_i = Ideia.objects.filter(criado_em__date__gte=self.inicio, criado_em__date__lte=self.fim)
            vistos = set()
            for i, autor, status in base_i.filter(autor_id__in=pids).values_list('id', 'autor_id', 'status'):
                vistos.add((i, autor))
                ideias[autor].append(status)
            for i, quem, status in base_i.filter(participantes__in=pids).values_list('id', 'participantes', 'status'):
                if (i, quem) not in vistos:
                    vistos.add((i, quem))
                    ideias[quem].append(status)
            lote['ideias'] = ideias
        except Exception:  # noqa: BLE001
            pass
        try:
            cap = defaultdict(list)
            cursos_cap = {}
            for a in (AtribuicaoCurso.objects.filter(colaborador_id__in=pids, curso__publicado=True,
                                                     curso__tipo=Curso.CAPACITACAO,
                                                     curso__prazo__range=(self.inicio, self.fim))
                      .select_related('curso')):
                cap[a.colaborador_id].append(a.curso)
                cursos_cap[a.curso_id] = a.curso
            lote['capacitacoes'] = cap
            ids_cursos = set(cursos_cap) | {c.id for c in self.focos()}
            comp = defaultdict(list)
            for c in Comprovante.objects.filter(curso_id__in=ids_cursos, colaborador_id__in=pids) \
                    .only('curso_id', 'colaborador_id', 'status', 'enviado_em'):
                comp[c.colaborador_id].append(c)
            lote['comprovantes'] = comp
        except Exception:  # noqa: BLE001
            pass
        self._lote = lote
        return self


def _resultado(base, chave, pontos, **extra):
    _c, numero, pilar, nome, descricao, maximo, icone = next(m for m in missoes_do_mes(base.inicio) if m[0] == chave)
    pontos = round(max(0.0, min(float(pontos), maximo)), 2)
    saida = {'chave': chave, 'numero': numero, 'pilar': pilar, 'nome': nome, 'descricao': descricao,
             'maximo': maximo, 'icone': icone, 'pontos': pontos, 'pontos_txt': fmt(pontos),
             'pct_barra': round(pontos * 100 / maximo, 1) if maximo else 0,
             'fonte': 'auto', 'aviso': '', 'resumo': '', 'status': 'cumprida' if pontos >= maximo else
             ('parcial' if pontos > 0 else 'pendente')}
    saida.update(extra)
    return saida


# ── PREVENIR ────────────────────────────────────────────────────────────────
def m_renova(base, loja):
    try:
        vendas = base.renova(loja)
    except Exception:  # noqa: BLE001
        return _resultado(base, 'renova', 0, aviso='A Visão Renova do SAP está fora do ar agora.', status='pendente')
    total = len(vendas)
    ok = sum(1 for chamado, dispensada in vendas if chamado or dispensada)
    if not total:
        return _resultado(base, 'renova', 5, resumo='Nenhuma operação Renova no ciclo: validada pelo sistema.',
                          pct=None, link='/sap/renova/')
    pct = round(ok * 100 / total, 1)
    return _resultado(base, 'renova', proporcional(5, ok, total), pct=pct, link='/sap/renova/',
                      resumo=f'{ok} de {total} operações com chamado ({fmt(pct)}% de conformidade).')


def m_checklojas(base, loja):
    from .models import LancamentoGuardiao
    lanc = base.lancamento(loja, LancamentoGuardiao.CHECKLOJAS)
    if lanc and lanc.data <= base.fim:
        quem = lanc.lancado_por.get_full_name() if lanc.lancado_por else ''
        return _resultado(base, 'checklojas', 5, fonte='registro', lancamento=lanc,
                          resumo=f'Registrado em {lanc.data:%d/%m}' + (f' por {quem}.' if quem else '.'))
    return _resultado(base, 'checklojas', 0, fonte='registro', lancamento=None,
                      status='pendente' if base.aberto else 'perdida',
                      aviso='Sem fonte automática: a loja registra aqui que fez o CheckLojas do mês.',
                      resumo=f'Prazo: {base.fim:%d/%m}.' if base.aberto else 'Não registrado no ciclo.')


def m_melhoria(base, pessoa):
    try:
        ideias = base.ideias(pessoa)
    except Exception:  # noqa: BLE001
        return _resultado(base, 'melhoria', 0, aviso='O Inovar está fora do ar agora.', status='pendente')
    aprovadas = sum(1 for s in ideias if s == 'APROVADA')
    analise = sum(1 for s in ideias if s in ('NOVA', 'EM_ANALISE'))
    pontos = 5 if aprovadas >= MELHORIA_MINIMO else 0
    resumo = f'{min(aprovadas, MELHORIA_MINIMO)} de {MELHORIA_MINIMO} contribuições validadas'
    if analise:
        resumo += f' · {analise} aguardando avaliação'
    return _resultado(base, 'melhoria', pontos, resumo=resumo + '.', link='/rotina-adm/guardiao/inovar/',
                      aprovadas=aprovadas, em_analise=analise,
                      status='cumprida' if pontos else ('parcial' if aprovadas or analise else 'pendente'))


def cursos_do_ciclo(base, pessoa):
    """[(curso, situação)] dos cursos com prazo no ciclo que alcançam a pessoa.

    situação: 'no_prazo', 'fora_prazo', 'recusado', 'pendente' (sem comprovante, prazo não venceu) ou 'perdido'.
    """
    from cursos.models import Comprovante
    cursos = []
    if base.focos() and base.cfg_cursos().no_escopo(pessoa):
        cursos += base.focos()
    cursos += base.capacitacoes(pessoa)
    if not cursos:
        return []
    comprovantes = defaultdict(list)
    for c in base.comprovantes(pessoa, cursos):
        comprovantes[c.curso_id].append(c)
    saida = []
    for curso in sorted(set(cursos), key=lambda c: (c.prazo, c.id)):
        validos = [c for c in comprovantes.get(curso.id, []) if c.status != Comprovante.RECUSADO]
        if any(_dia(c.enviado_em) <= curso.prazo for c in validos):
            situacao = 'no_prazo'
        elif validos:
            situacao = 'fora_prazo'
        elif comprovantes.get(curso.id):
            situacao = 'recusado'
        else:
            situacao = 'pendente' if base.hoje <= curso.prazo else 'perdido'
        saida.append((curso, situacao))
    return saida


def m_evolucao(base, pessoa):
    try:
        cursos = cursos_do_ciclo(base, pessoa)
    except Exception:  # noqa: BLE001
        logger.warning('Missão Guardião: cursos fora', exc_info=True)
        return _resultado(base, 'evolucao', 0, aviso='Os cursos estão fora do ar agora.', status='pendente', cursos=[])
    if not cursos:
        return _resultado(base, 'evolucao', 5, cursos=[], link='/cursos/',
                          resumo='Nenhum curso atribuído neste ciclo: missão sem pendência.')
    feitos = sum(1 for _c, s in cursos if s == 'no_prazo')
    pontos = 5 if feitos == len(cursos) else 0
    nomes = {'no_prazo': 'concluído no prazo', 'fora_prazo': 'concluído fora do prazo', 'recusado':
             'comprovante recusado', 'pendente': 'aguardando conclusão', 'perdido': 'não realizado'}
    lista = [{'curso': c, 'situacao': s, 'rotulo': nomes[s]} for c, s in cursos]
    em_aberto = any(s in ('pendente', 'recusado') for _c, s in cursos)
    return _resultado(base, 'evolucao', pontos, cursos=lista, link='/cursos/',
                      status='cumprida' if pontos else ('pendente' if em_aberto else 'perdida'),
                      resumo=f'{feitos} de {len(cursos)} curso(s) concluído(s) no prazo.')


# ── PROTEGER ────────────────────────────────────────────────────────────────
def _regularizada_no_prazo(base, c):
    return bool(c.regularizada_em and _dia(c.regularizada_em) <= base.fim)


def m_lvut(base, loja, contagens):
    """As 16 contagens do mês (4 categorias × 4 janelas) e a situação de cada uma; 4 no mês em que só vale a última."""
    from .models import ContagemEstoque
    js, cada = janelas_que_valem(base.inicio, base.fim), por_contagem(base.inicio)
    grade, conquistadas, bloqueadas, pendentes, perdidas = [], 0, 0, 0, 0
    for chave, nome in ContagemEstoque.CATEGORIAS:
        icone, _cor = servicos.VISUAL_ESTOQUE[chave]
        celulas = []
        for n, de, ate in js:
            daqui = [c for c in contagens if c.categoria == chave and de <= c.data <= ate]
            limpa = next((c for c in daqui if not c.divergencias), None)
            recuperada = next((c for c in daqui if c.divergencias and _regularizada_no_prazo(base, c)), None)
            presa = next((c for c in daqui if c.divergencias and not c.regularizada_em), None)
            if limpa or recuperada:
                situacao, ref = ('conquistada', limpa) if limpa else ('recuperada', recuperada)
                conquistadas += 1
            elif presa and base.aberto:
                situacao, ref = 'bloqueada', presa
                bloqueadas += 1
            elif daqui:
                situacao, ref = 'perdida', daqui[-1]      # divergência não regularizada até o fechamento
                perdidas += 1
            elif base.hoje <= ate:
                situacao, ref = 'pendente', None
                pendentes += 1
            else:
                situacao, ref = 'nao_realizada', None
                perdidas += 1
            celulas.append({'janela': n, 'de': de, 'ate': ate, 'situacao': situacao, 'contagem': ref,
                            'atual': de <= base.hoje <= ate})
        grade.append({'chave': chave, 'nome': nome, 'icone': icone, 'celulas': celulas,
                      'pontos': fmt(cada * sum(1 for c in celulas
                                                if c['situacao'] in ('conquistada', 'recuperada')))})
    pontos = conquistadas * cada
    extra = {}
    if base.inicio in LVUT_SO_A_ULTIMA:
        _n, de, ate = js[0]
        extra = {'descricao': 'Quatro categorias: neste mês vale só a última contagem', 'so_a_ultima': True,
                 'aviso': f'Neste mês só vale a última contagem de cada categoria, feita de {de:%d} a {ate:%d/%m}: '
                          f'{por_contagem_txt(base.inicio)} cada uma.'}
    return _resultado(base, 'lvut', pontos, **extra, grade=grade, janelas=js, conquistadas=conquistadas, bloqueadas=bloqueadas,
                      pendentes=pendentes, perdidas=perdidas, total_contagens=len(js) * 4,
                      resumo=f'{conquistadas} de {len(js) * 4} contagens conquistadas'
                             + (f' · {bloqueadas} bloqueada(s) por divergência' if bloqueadas else '') + '.')


def itens_da_contagem(c):
    """Itens contados; contagem anterior ao campo (nulo) vale como itens = divergências."""
    return c.itens_contados if c.itens_contados else c.divergencias


def m_recuperacao(base, contagens):
    """Ciclo 1: 10 × regularizadas no prazo ÷ encontradas. Antes dele: começa com os 10 pontos e desconta as
    divergências em aberto na proporção do contado no mês.

    Até nov/2026: pontos = 10 × (1 − divergências em aberto ÷ itens contados). Regularizar devolve os pontos; com o
    ciclo fechado, o que foi regularizado depois do fechamento continua descontando.
    """
    contado = sum(itens_da_contagem(c) for c in contagens if c.data <= base.hoje)
    com_div = [c for c in contagens if c.divergencias and c.data <= base.hoje]
    if base.novo:
        return _recuperacao_ciclo_1(base, com_div, contado)
    em_aberto = [c for c in com_div if not _regularizada_no_prazo(base, c)]
    div_aberto = sum(c.divergencias for c in em_aberto)
    div_resolvidas = sum(c.divergencias for c in com_div if _regularizada_no_prazo(base, c))
    abertas = [c for c in com_div if not c.regularizada_em]       # as que ainda dá para regularizar na tela
    extra = {'abertas': abertas, 'contado': contado, 'div_aberto': div_aberto, 'div_resolvidas': div_resolvidas}
    if not contado:
        return _resultado(base, 'recuperacao', 10, pct=None, **extra,
                          resumo='Nenhuma contagem no ciclo ainda: a missão começa com os 10 pontos.')
    conforme = max(contado - div_aberto, 0)
    pct = round(conforme * 100 / contado, 2)
    pontos = proporcional(10, conforme, contado)
    status = 'cumprida' if pontos >= 10 else ('parcial' if base.aberto else 'perdida')
    if not div_aberto:
        resumo = f'Nenhuma divergência em aberto em {contado} item(ns) contado(s).'
    else:
        resumo = (f'{div_aberto} divergência(s) em aberto em {contado} item(ns) contado(s) '
                  f'(−{fmt(round(10 - pontos, 2))} pts).')
    if div_resolvidas:
        resumo += f' {div_resolvidas} regularizada(s).'
    return _resultado(base, 'recuperacao', pontos, pct=pct, status=status, resumo=resumo, **extra)


def _recuperacao_ciclo_1(base, com_div, contado):
    """10 × divergências regularizadas até o fim do mês ÷ divergências do mês; sem divergência = 10.

    A contagem por bipagem é resolvida item a item: cada item tratado já conta, sem esperar o último.
    """
    maximo = base.maximo('recuperacao')
    total = sum(c.divergencias for c in com_div)
    feitas = sum(c.divergencias if _regularizada_no_prazo(base, c)
                 else min(getattr(c, 'itens_ok', 0), c.divergencias) for c in com_div)
    extra = {'abertas': [c for c in com_div if not c.regularizada_em], 'contado': contado,
             'div_aberto': total - feitas, 'div_resolvidas': feitas, 'div_total': total}
    if not total:
        return _resultado(base, 'recuperacao', maximo, pct=None, **extra,
                          resumo='Nenhuma divergência no mês: pontuação integral.')
    pontos = proporcional(maximo, feitas, total)
    pct = round(feitas * 100 / total, 1)
    return _resultado(base, 'recuperacao', pontos, pct=pct, **extra,
                      status='cumprida' if feitas == total else (('parcial' if feitas else 'pendente') if base.aberto
                                                                 else 'perdida'),
                      resumo=f'{feitas} de {total} divergência(s) regularizada(s) no prazo ({fmt(pct)}%).')


def m_fiscal(base, loja):
    pdvs = base.pdvs(loja)
    if pdvs is None:
        return _resultado(base, 'fiscal', 0, aviso='A Visão SAP está fora do ar agora.', status='pendente')
    try:
        linhas = base.linhas_fiscais(loja, pdvs)
    except Exception:  # noqa: BLE001
        return _resultado(base, 'fiscal', 0, aviso='A Visão SAP está fora do ar agora.', status='pendente')
    corte = base.corte()

    def regularizada(ativa, sumiu_em, resolvida, resolvida_em):
        if not ativa:
            return bool(sumiu_em is None or _dia(sumiu_em) <= base.fim)
        if resolvida and resolvida_em and _dia(resolvida_em) <= base.fim:
            return not (corte and resolvida_em < corte)   # o SAP releu e a venda continua lá: não saiu
        return False

    total = len(linhas)
    ok = sum(1 for l in linhas if regularizada(*l))
    if not total:
        return _resultado(base, 'fiscal', 10, pct=None, link='/sap/?grupo=sem_nf',
                          resumo='Nenhuma pendência fiscal no ciclo: validada pelo sistema.')
    pct = round(ok * 100 / total, 1)
    return _resultado(base, 'fiscal', proporcional(10, ok, total), pct=pct, link='/sap/?grupo=sem_nf', abertas=total - ok,
                      resumo=f'{ok} de {total} pendência(s) "Sem NF" regularizada(s) ({fmt(pct)}%).')


# ── GARANTIR ────────────────────────────────────────────────────────────────
PAUSAS = ('intervalo', 'almoco', 'pausa', 'descanso')


def e_pausa(atividade):
    """Intervalo/almoço na Rotina Gerencial: não é atividade a cumprir (10/12/2026)."""
    titulo = _texto(atividade.titulo)
    return any(titulo == p or titulo.startswith(p + ' ') for p in PAUSAS)


def _texto(texto):
    import unicodedata
    t = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(t.split())


def m_agenda(base, pessoa, loja):
    """Check-list diário da loja (até o horário) + Rotina Gerencial da pessoa (no próprio dia)."""
    ate = base.ate
    dias = [base.inicio + timedelta(days=n) for n in range(max((ate - base.inicio).days + 1, 0))]
    previstos = check_prazo = check_atrasado = 0
    if loja is not None:
        prev, lista = base.checklist(loja)
        marcadas = defaultdict(dict)
        for item_id, horario, dia, feito_em in lista:
            marcadas[dia][item_id] = horario is None or timezone.localtime(feito_em).time() <= horario
        for d in dias:
            feitos = marcadas.get(d, {})
            if d.weekday() == 6 and not feitos:
                continue                                  # domingo sem nada marcado: loja fechada
            do_dia = prev.do_dia(loja.id, d, feitos.keys())
            previstos += len(do_dia) if d < base.hoje else len(feitos)
            check_prazo += sum(1 for ok in feitos.values() if ok)
            check_atrasado += sum(1 for ok in feitos.values() if not ok)
    rot_prev = rot_prazo = rot_fora = 0
    rotina, atividades, concl = base.rotina(pessoa)
    atividades = [a for a in atividades if not e_pausa(a)]
    for d in dias:
        for a in atividades:
            if a.dia_semana != d.weekday() or (_dia(a.criada_em) or d) > d:
                continue
            feita = concl.get((a.id, d))
            if d < base.hoje or feita:
                rot_prev += 1
                rot_prazo += 1 if (feita and feita <= d) else 0
                rot_fora += 1 if (feita and feita > d) else 0
    dem_prev = dem_prazo = 0
    if base.novo:
        for prazo, feita in base.demandas(pessoa):
            if prazo < base.hoje or feita:                # com prazo por vencer e não feita, ainda dá tempo
                dem_prev += 1
                dem_prazo += 1 if (feita and feita <= prazo) else 0
    total = previstos + rot_prev + dem_prev
    ok = check_prazo + rot_prazo + dem_prazo
    if not total:
        return _resultado(base, 'agenda', 0, pct=None, status='pendente',
                          aviso='Nenhuma atividade prevista: monte o check-list da loja e a Rotina Gerencial.',
                          detalhe={'check_prev': 0, 'check_ok': 0, 'rot_prev': 0, 'rot_ok': 0, 'dem_prev': 0, 'dem_ok': 0,
                                   'tem_rotina': bool(rotina)})
    pct = round(ok * 100 / total, 2)
    # 10/12/2026: "os pontos não estão contando corretamente" — o resumo diz o que ficou de fora e por quê.
    partes = []
    if previstos:
        p = f'check-list {check_prazo} de {previstos} no horário'
        if check_atrasado:
            p += (f' ({check_atrasado} marcado{"s" if check_atrasado > 1 else ""} depois do horário: '
                  f'não conta{"m" if check_atrasado > 1 else ""})')
        partes.append(p)
    if rot_prev:
        p = f'rotina {rot_prazo} de {rot_prev} concluídas no dia'
        sem = rot_prev - rot_prazo - rot_fora
        extra = ([f'{rot_fora} concluída{"s" if rot_fora > 1 else ""} fora do dia'] if rot_fora else []) + \
                ([f'{sem} sem conclusão'] if sem else [])
        if extra:
            p += f' ({", ".join(extra)})'
        partes.append(p)
    elif rotina is None:
        partes.append('sem Rotina Gerencial ativa')
    if dem_prev:
        partes.append(f'demandas {dem_prazo} de {dem_prev} no prazo')
    return _resultado(base, 'agenda', proporcional(base.maximo('agenda'), ok, total), pct=pct,
                      detalhe={'check_prev': previstos, 'check_ok': check_prazo, 'check_atrasado': check_atrasado,
                               'rot_prev': rot_prev, 'rot_ok': rot_prazo, 'rot_fora': rot_fora,
                               'dem_prev': dem_prev, 'dem_ok': dem_prazo,
                               'tem_rotina': bool(rotina)},
                      resumo=f'{ok} de {total} atividades no prazo ({fmt(pct)}%): ' + '; '.join(partes) + '.')


def m_estoque_total(base, loja):
    """Contagem mensal do estoque total, lançada por quem gere. Ciclo 1: chips e demais categorias, os dois juntos."""
    from .models import LancamentoGuardiao
    maximo = base.maximo('estoque_total')
    lanc = base.lancamento(loja, LancamentoGuardiao.ESTOQUE_TOTAL)
    aviso = 'Sem fonte automática: quem gere lança o resultado da contagem mensal do estoque.'
    alvo = (f'Alvo: chips {ESTOQUE_CHIPS_MINIMO}% e demais categorias {ESTOQUE_TOTAL_MINIMO}%' if base.novo
            else f'Alvo mínimo: {ESTOQUE_TOTAL_MINIMO}%')
    if lanc is None or lanc.valor is None or (base.novo and lanc.valor_chips is None):
        falta = 'falta o índice dos chips' if lanc is not None and lanc.valor is not None else 'aguardando o resultado da contagem'
        return _resultado(base, 'estoque_total', 0, fonte='manual', aviso=aviso, lancamento=lanc, pct=None,
                          indices=[], status='pendente' if base.aberto else 'perdida', resumo=f'{alvo} · {falta}.')
    demais = float(lanc.valor)
    if not base.novo:
        pontos = maximo if demais >= ESTOQUE_TOTAL_MINIMO else 0
        return _resultado(base, 'estoque_total', pontos, fonte='manual', aviso=aviso, lancamento=lanc, pct=demais,
                          indices=[], status='cumprida' if pontos else 'perdida',
                          resumo=f'{alvo} · {fmt(demais)}% de conformidade.')
    chips = float(lanc.valor_chips)
    indices = [{'nome': 'Chips', 'valor': chips, 'valor_txt': fmt(chips), 'minimo': ESTOQUE_CHIPS_MINIMO,
                'ok': chips >= ESTOQUE_CHIPS_MINIMO},
               {'nome': 'Demais categorias', 'valor': demais, 'valor_txt': fmt(demais), 'minimo': ESTOQUE_TOTAL_MINIMO,
                'ok': demais >= ESTOQUE_TOTAL_MINIMO}]
    pontos = maximo if all(i['ok'] for i in indices) else 0
    abaixo = ' e '.join(i['nome'].lower() for i in indices if not i['ok'])
    return _resultado(base, 'estoque_total', pontos, fonte='manual', aviso=aviso, lancamento=lanc, pct=None,
                      indices=indices, status='cumprida' if pontos else 'perdida',
                      resumo=f'{alvo} · chips {fmt(chips)}% e demais {fmt(demais)}%'
                             + (f': {abaixo} abaixo do mínimo.' if abaixo else '.'))


def aprovacao_das_fotos(evidencias):
    """% de aprovação das fotos do estoque já avaliadas (o desempate do ranking); None sem foto avaliada."""
    avaliadas = [e for e in evidencias if e.ambiente == e.ESTOQUE and e.status != e.PENDENTE]
    if not avaliadas:
        return None
    return round(sum(1 for e in avaliadas if e.status == e.APROVADA) * 100 / len(avaliadas), 2)


def m_organizacao(base, loja):
    """Fotos da loja e do estoque no mês. A pontuação vale desde o envio completo e cai se Operações reprovar."""
    from .models import EvidenciaGuardiao as E
    fotos = [e for e in base.evidencias(loja) if _dia(e.enviada_em) <= base.fim]
    ambientes = []
    for chave, nome in E.AMBIENTES:
        daqui = [e for e in fotos if e.ambiente == chave]
        validas = [e for e in daqui if e.status != E.REPROVADA]
        ambientes.append({'chave': chave, 'nome': nome, 'fotos': daqui, 'ok': bool(validas),
                          'aprovado': any(e.status == E.APROVADA for e in daqui), 'reprovado': bool(daqui) and not validas})
    pendentes = sum(1 for e in fotos if e.status == E.PENDENTE)
    completo = all(a['ok'] for a in ambientes)
    extra = {'ambientes': ambientes, 'fotos': len(fotos), 'fotos_pendentes': pendentes,
             'aprovacao': aprovacao_das_fotos(fotos), 'fonte': 'registro'}
    if completo:
        resumo = ('Fotos enviadas no prazo, aguardando a aprovação de Operações.' if pendentes
                  else 'Fotos enviadas no prazo e aprovadas por Operações.')
        return _resultado(base, 'organizacao', base.maximo('organizacao'), resumo=resumo, **extra)
    partes = [f'{a["nome"].lower()} {"com as fotos reprovadas" if a["reprovado"] else "sem foto"}'
              for a in ambientes if not a['ok']]
    return _resultado(base, 'organizacao', 0, **extra,
                      status=('parcial' if fotos else 'pendente') if base.aberto else 'perdida',
                      resumo=(f'Prazo: {base.fim:%d/%m} · ' if base.aberto else 'Envio incompleto no mês: ')
                             + ' e '.join(partes) + '.')


AVISO_ASSIDUIDADE = 'A validar: a forma de apuração ainda depende de RH, DP e Jurídico.'


def m_assiduidade(base, pessoa):
    """10 pontos pela presença, proporcionais aos dias do ponto (``guardiao_ponto``)."""
    from . import guardiao_ponto as gp
    maximo = base.maximo('assiduidade')
    try:
        c = base.ponto(pessoa)
    except Exception:  # noqa: BLE001
        logger.warning('Missão Guardião: ponto fora', exc_info=True)
        return _resultado(base, 'assiduidade', 0, aviso='O ponto está fora do ar agora.', status='pendente', ponto=None)
    sem = {gp.SEM_PONTO: 'Sem cadastro de ponto ligado a esta pessoa: não dá para apurar.',
           gp.DISPENSADO: 'Pessoa dispensada de bater ponto: RH e DP ainda vão definir como apurar.',
           gp.SEM_DADOS: 'O ponto deste período ainda não foi sincronizado.'}.get(c['motivo'])
    if sem:
        return _resultado(base, 'assiduidade', 0, aviso=sem, status='pendente', ponto=None,
                          resumo='Aguardando os dados do ponto.')
    if not c['elegiveis']:
        return _resultado(base, 'assiduidade', maximo, aviso=AVISO_ASSIDUIDADE, pct=None, ponto=c,
                          resumo='Nenhum dia de trabalho fechado no mês até agora: nada a descontar.' if base.aberto
                          else 'Nenhum dia de trabalho no mês (férias ou afastamento): nada a descontar.')
    pontos = proporcional(maximo, c['cumpridos'], c['elegiveis'])
    pct = round(c['cumpridos'] * 100 / c['elegiveis'], 1)
    return _resultado(base, 'assiduidade', pontos, aviso=AVISO_ASSIDUIDADE, ponto=c, pct=pct,
                      resumo=f'{c["cumpridos"]} de {c["elegiveis"]} dias presentes ({fmt(pct)}%).',
                      status='cumprida' if pontos >= maximo else ('parcial' if base.aberto or pontos else 'perdida'))


# ── Agenda de Missões (quadro) ───────────────────────────────────────────────
def cartoes_da_agenda(base, pessoa, loja, missoes, contagens):
    """Os cartões do ciclo: as missões com entrega (CheckLojas, curso, contagens, divergências) + as manuais."""
    from .models import ContagemEstoque, MissaoAgenda
    cartoes = []

    def cartao(titulo, tipo, prazo, status, link='', obj=None):
        cartoes.append({'titulo': titulo, 'tipo': tipo, 'prazo': prazo, 'status': status, 'link': link,
                        'manual': obj is not None, 'obj': obj,
                        'atrasada': status != 'CUMPRIDA' and prazo is not None and prazo < base.hoje})

    m = {x['chave']: x for x in missoes}
    if loja is not None:
        cartao('CheckLojas Mensal', 'Mensal', base.fim,
               'CUMPRIDA' if m['checklojas']['pontos'] else 'ATRIBUIDA', 'missoes#checklojas')
        if base.novo:
            org = m['organizacao']
            cartao('Organização de Loja — fotos da loja e do estoque', 'Mensal', base.fim,
                   'CUMPRIDA' if org['pontos'] else ('EM_ACAO' if org.get('fotos') else 'ATRIBUIDA'), 'missoes#organizacao')
            est = m['estoque_total']
            cartao('Segurança de Estoque — contagem mensal', 'Mensal', base.fim,
                   'CUMPRIDA' if est.get('indices') else 'ATRIBUIDA', 'missoes#estoque_total')
    for linha in m['evolucao'].get('cursos', []):
        status = {'no_prazo': 'CUMPRIDA', 'fora_prazo': 'CUMPRIDA', 'recusado': 'EM_ACAO'}.get(linha['situacao'], 'ATRIBUIDA')
        cartao(f'{m["evolucao"]["nome"]} — {linha["curso"].titulo}', 'Curso do mês', linha['curso'].prazo, status, '/cursos/')
    if loja is not None:
        nomes = dict(ContagemEstoque.CATEGORIAS)
        for n, de, ate in janelas_que_valem(base.inicio, base.fim):
            if de > base.hoje + timedelta(days=6):
                continue                                  # janela que ainda vai começar daqui a mais de uma semana
            feitas = {c.categoria for c in contagens if de <= c.data <= ate}
            status = 'CUMPRIDA' if len(feitas) == len(nomes) else ('EM_ACAO' if feitas else 'ATRIBUIDA')
            cartao(f'Contagem LVUT — janela {n} ({de:%d/%m} a {ate:%d/%m})', 'Semanal', ate, status, 'lvut')
        for c in contagens:
            if c.divergencias:
                cartao(f'Tratamento de divergências — {nomes.get(c.categoria, c.categoria)} ({c.data:%d/%m})',
                       'Operacional', base.fim, 'CUMPRIDA' if c.regularizada_em else 'EM_ACAO', 'lvut')
    for obj in MissaoAgenda.objects.filter(pessoa=pessoa).filter(
            Q(prazo__range=(base.inicio, base.fim)) | Q(prazo__lt=base.inicio, status__in=['ATRIBUIDA', 'EM_ACAO'],
                                                        criado_em__date__lte=base.fim)):
        cartao(obj.titulo, obj.get_origem_display(), obj.prazo, obj.status, obj=obj)
    cartoes.sort(key=lambda c: (c['prazo'] or date.max, c['titulo']))
    return cartoes


# ── Junta tudo ──────────────────────────────────────────────────────────────
def calcular(pessoa, mes_texto=None, hoje=None, base=None, com_cartoes=True, loja=None):
    """A Missão Guardião da pessoa no mês: as missões, pilares, total, nível e o quadro da agenda.

    ``loja``: a escolhida na tela por quem atende mais de uma. Sem ela, a do setor principal. O ranking de quem atende
    mais de uma é a média delas (``media_das_lojas``).
    """
    if base is None:
        base = Base(*periodo(mes_texto, hoje))
    loja = loja or servicos.loja_principal(pessoa)
    contagens = base.contagens(loja) if loja is not None else []
    sem_loja = 'Sem loja no setor principal: a missão da loja não se aplica.'
    missoes = []
    for chave in [m[0] for m in missoes_do_mes(base.inicio)]:
        try:
            if chave == 'renova':
                r = m_renova(base, loja) if loja else _resultado(base, 'renova', 0, aviso=sem_loja, status='pendente')
            elif chave == 'checklojas':
                r = m_checklojas(base, loja) if loja else _resultado(base, 'checklojas', 0, aviso=sem_loja, status='pendente')
            elif chave == 'melhoria':
                r = m_melhoria(base, pessoa)
            elif chave == 'evolucao':
                r = m_evolucao(base, pessoa)
            elif chave == 'lvut':
                r = m_lvut(base, loja, contagens) if loja else _resultado(base, 'lvut', 0, aviso=sem_loja, status='pendente')
            elif chave == 'recuperacao':
                r = m_recuperacao(base, contagens) if loja else _resultado(base, 'recuperacao', 0, aviso=sem_loja, status='pendente')
            elif chave == 'fiscal':
                r = m_fiscal(base, loja) if loja else _resultado(base, 'fiscal', 0, aviso=sem_loja, status='pendente')
            elif chave == 'agenda':
                r = m_agenda(base, pessoa, loja)
            elif chave == 'assiduidade':
                r = m_assiduidade(base, pessoa)
            elif chave == 'organizacao':
                r = m_organizacao(base, loja) if loja else _resultado(base, 'organizacao', 0, aviso=sem_loja, status='pendente')
            else:
                r = m_estoque_total(base, loja) if loja else _resultado(base, 'estoque_total', 0, aviso=sem_loja, status='pendente')
        except Exception:  # noqa: BLE001 — uma missão com erro não derruba a central
            logger.exception('Missão Guardião: erro na missão %s', chave)
            r = _resultado(base, chave, 0, aviso='Não deu para calcular esta missão agora.', status='pendente')
        missoes.append(r)

    pilares = []
    for chave, nome, maximo, lema in PILARES:
        pts = round(sum(m['pontos'] for m in missoes if m['pilar'] == chave), 2)
        pilares.append({'chave': chave, 'nome': nome, 'maximo': maximo, 'lema': lema, 'pontos': pts,
                        'pontos_txt': fmt(pts), 'pct': round(pts * 100 / maximo, 1),
                        'missoes': [m for m in missoes if m['pilar'] == chave]})
    total = round(sum(m['pontos'] for m in missoes), 2)
    saida = {
        'pessoa': pessoa, 'loja': loja, 'inicio': base.inicio, 'fim': base.fim, 'hoje': base.hoje,
        'aberto': base.aberto, 'missoes': missoes, 'por_chave': {m['chave']: m for m in missoes},
        'pilares': pilares, 'total': total, 'total_txt': fmt(total), 'nivel': nivel(total),
        'faltam_txt': fmt(round(100 - total, 2)), 'regras_novas': base.novo,
        'ciclo': f'{base.inicio.month:02d}/{base.inicio.year}',
        'mes_extenso': f'{MESES[base.inicio.month - 1]} de {base.inicio.year}',
    }
    if com_cartoes:
        cartoes = cartoes_da_agenda(base, pessoa, loja, missoes, contagens)
        abertas = [c for c in cartoes if c['status'] != 'CUMPRIDA']
        saida.update({
            'cartoes': cartoes,
            'colunas': [{'status': s, 'nome': n, 'cartoes': [c for c in cartoes if c['status'] == s]}
                        for s, n in (('ATRIBUIDA', 'Missão Atribuída'), ('EM_ACAO', 'Missão em Ação'),
                                     ('CUMPRIDA', 'Missão Cumprida'))],
            'abertas': len(abertas), 'concluidas': len(cartoes) - len(abertas),
            'atrasadas': [c for c in abertas if c['atrasada']],
            'proximas': [c for c in abertas if not c['atrasada']][:6],
        })
    return saida


def guardioes():
    """Quem joga: Rotina ADM liberada (pessoa ou grupo) e setor principal de loja."""
    return ranking.analistas_com_acesso()


def lojas_do_ranking(pessoa, inicio):
    """As lojas que contam para a pessoa no mês: todas as dela, de dezembro/2026 em diante; antes, só a principal."""
    principal = servicos.loja_principal(pessoa)
    if principal is None:
        return []
    return servicos.lojas_da_pessoa(pessoa) if ciclo_novo(inicio) else [principal]


def _media(resultados):
    """{total, pilares, aprovacao} de uma pessoa: com mais de uma loja, a média das lojas (28/12/2026)."""
    def media(valores):
        return round(sum(valores) / len(valores), 2)
    aprovacoes = [a for a in (r['por_chave'].get('organizacao', {}).get('aprovacao') for r in resultados) if a is not None]
    return {'total': media([r['total'] for r in resultados]),
            'pilares': {pl['chave']: media([r['pilares'][n]['pontos'] for r in resultados])
                        for n, pl in enumerate(resultados[0]['pilares'])},
            'aprovacao': media(aprovacoes) if aprovacoes else None}


def media_das_lojas(pessoa, mes_texto=None, hoje=None, pronto=None):
    """O que vale no ranking para quem atende mais de uma loja: os pontos de cada uma e a média. None com uma só.

    ``pronto``: o ``calcular`` da loja que já está na tela, para não fazer a mesma conta de novo.
    """
    inicio, fim, hoje = periodo(mes_texto, hoje)
    lojas = lojas_do_ranking(pessoa, inicio)
    if len(lojas) < 2:
        return None
    base = Base(inicio, fim, hoje).preparar([pessoa])
    resultados = [pronto if pronto and pronto['loja'] == l else calcular(pessoa, base=base, com_cartoes=False, loja=l)
                  for l in lojas]
    total = _media(resultados)['total']
    return {'total': total, 'total_txt': fmt(total),
            'lojas': [{'loja': r['loja'], 'total': r['total'], 'total_txt': r['total_txt']} for r in resultados]}


def _nome_das_lojas(lojas):
    """"Loja Laranjeiras + Porto Canoa"."""
    return ' + '.join([lojas[0].name] + [l.name[4:].strip() for l in lojas[1:]]) if lojas else ''


def ranking_do_mes(mes_texto=None, hoje=None):
    """Guardiões em Destaque: todos os Guardiões do mês, do maior total para o menor (guardado 5 min).

    Desempate: maior % de aprovação nas fotos do estoque; persistindo, ordem alfabética. Mês homologado sai do
    que foi guardado na homologação, inclusive quem já saiu da loja.
    """
    inicio, fim, hoje = periodo(mes_texto, hoje)
    fech = fechamento(inicio)
    if fech is not None and fech.homologado_em:
        linhas = _linhas(fech.linhas, _pessoas_por_id([g['id'] for g in fech.linhas]))
    else:
        linhas = _linhas(*_calculado(inicio, fim, hoje))
    return {'inicio': inicio, 'fim': fim, 'linhas': linhas, 'fechamento': fech}


def _pessoas_por_id(ids):
    from users.models import User
    return {p.id: p for p in User.objects.filter(id__in=ids).select_related('sector')}


def _calculado(inicio, fim, hoje, usar_cache=True):
    """([{id, nome, loja, total, pilares, aprovacao}], {id: pessoa}) de todos os Guardiões, calculado agora."""
    pessoas = list(guardioes().order_by('id').prefetch_related('sectors'))
    chave = f'rotina_adm:guardiao:ranking:v4:{inicio:%Y%m}:{hoje:%Y%m%d}:' + ','.join(str(p.id) for p in pessoas)[:180]
    guardado = cache.get(chave) if usar_cache else None
    if guardado is None:
        base = Base(inicio, fim, hoje).preparar(pessoas)
        guardado = []
        for p in pessoas:
            lojas = lojas_do_ranking(p, inicio)
            r = _media([calcular(p, base=base, com_cartoes=False, loja=l) for l in lojas or [None]])
            guardado.append({'id': p.id, 'nome': p.get_full_name() or p.username, 'loja': _nome_das_lojas(lojas), **r})
        cache.set(chave, guardado, 300)
    return guardado, {p.id: p for p in pessoas}


def _linhas(guardado, por_id):
    linhas = []
    for g in guardado:
        p = por_id.get(g['id'])
        if p is None:
            continue
        aprovacao = g.get('aprovacao')
        linhas.append({'pessoa': p, 'nome': g['nome'], 'loja': g['loja'],
                       'total': g['total'], 'total_txt': fmt(g['total']), 'nivel': nivel(g['total']),
                       'aprovacao': aprovacao, 'aprovacao_txt': fmt(aprovacao) if aprovacao is not None else '',
                       'elegivel': g['total'] >= DESTAQUE_MINIMO,
                       'pilares': [{'chave': c, 'pontos': g['pilares'].get(c, 0), 'pontos_txt': fmt(g['pilares'].get(c, 0)),
                                    'maximo': m, 'pct': round(g['pilares'].get(c, 0) * 100 / m, 1)}
                                   for c, _n, m, _l in PILARES]})
    linhas.sort(key=lambda l: (-l['total'], -(l['aprovacao'] if l['aprovacao'] is not None else -1), l['nome'].lower()))
    for n, l in enumerate(linhas, start=1):
        l['posicao'] = n
    return linhas


def podio(linhas, inicio):
    """O Top 3 do mês: no Ciclo 1 só quem tem 85 pontos ou mais, com o prêmio de cada lugar; antes, os 3 primeiros."""
    if not ciclo_novo(inicio):
        return [l for l in linhas[:3] if l['total'] > 0]
    return [{**l, 'premio': PREMIOS[n]} for n, l in enumerate([l for l in linhas if l['elegivel']][:3])]


# ── Ciclo de bonificação (quatro meses) ──────────────────────────────────────
def ciclo_de(inicio):
    """(número, [meses do ciclo]) do ciclo de bonificação a que o mês pertence, ou None."""
    for numero, de, ate in CICLOS:
        if de <= inicio <= ate:
            meses, m = [], de
            while m <= ate:
                meses.append(m)
                m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
            return numero, meses
    return None


def jornada_do_ciclo(pessoa, inicio, hoje=None):
    """Os meses do ciclo com os pontos da pessoa, a média dos que já começaram, o nível e a bonificação.

    A média é 100 só quando todos os meses têm 100: é o "100% durante todo o ciclo" da Missão de Excelência.
    """
    hoje = hoje or timezone.localdate()
    ciclo = ciclo_de(inicio)
    if ciclo is None:
        return None
    numero, meses = ciclo
    lista, pontos = [], []
    for m in meses:
        item = {'inicio': m, 'nome': MESES[m.month - 1].capitalize(), 'ano': m.year, 'total': None, 'total_txt': '',
                'homologado': False, 'futuro': m > hoje, 'atual': m == hoje.replace(day=1), 'foco': m == inicio}
        if not item['futuro']:
            rk = ranking_do_mes(f'{m:%Y-%m}', hoje)
            linha = next((l for l in rk['linhas'] if l['pessoa'].id == pessoa.id), None)
            item['homologado'] = bool(rk['fechamento'] and rk['fechamento'].homologado_em)
            if linha:
                item.update(total=linha['total'], total_txt=linha['total_txt'], nivel=linha['nivel'])
                pontos.append(linha['total'])
        lista.append(item)
    media = round(sum(pontos) / len(pontos), 2) if pontos else None
    nv = nivel(media) if media is not None else None
    return {'numero': numero, 'meses': lista, 'media': media, 'media_txt': fmt(media), 'nivel': nv,
            'bonificacao': BONIFICACAO[nv['classe']] if nv else '',
            'parcial': not all(i['homologado'] for i in lista), 'contados': len(pontos)}


# ── Fechamento do mês ────────────────────────────────────────────────────────
def fechamento(inicio):
    from .models import FechamentoGuardiao
    return (FechamentoGuardiao.objects.filter(competencia=inicio)
            .select_related('dp_validado_por', 'homologado_por').first())


def homologado(inicio):
    from .models import FechamentoGuardiao
    return FechamentoGuardiao.objects.filter(competencia=inicio, homologado_em__isnull=False).exists()


def fotos_sem_avaliacao(inicio):
    """Quantas fotos do mês, das lojas que têm Guardião, ainda esperam a avaliação de Operações."""
    from .models import EvidenciaGuardiao
    lojas = {l.id for p in guardioes().prefetch_related('sectors') for l in lojas_do_ranking(p, inicio)}
    return EvidenciaGuardiao.objects.filter(competencia=inicio, status=EvidenciaGuardiao.PENDENTE,
                                            loja_id__in=lojas).count()


def validar_dp(inicio, user, hoje=None):
    """Registra que o DP validou a assiduidade do mês. Devolve o erro, ou ''."""
    from .models import FechamentoGuardiao
    erro = erro_para_fechar(inicio, hoje)
    if erro:
        return erro
    fech, _ = FechamentoGuardiao.objects.get_or_create(competencia=inicio)
    if fech.dp_validado_em:
        return 'A assiduidade deste mês já foi validada.'
    fech.dp_validado_por, fech.dp_validado_em = user, timezone.now()
    fech.save(update_fields=['dp_validado_por', 'dp_validado_em'])
    return ''


def homologar(inicio, user, hoje=None):
    """Homologa o mês e guarda o ranking como está. Devolve o erro, ou ''."""
    from .models import FechamentoGuardiao
    hoje = hoje or timezone.localdate()
    erro = erro_para_fechar(inicio, hoje)
    if erro:
        return erro
    fech = fechamento(inicio)
    if fech is not None and fech.homologado_em:
        return 'Este mês já foi homologado.'
    if fech is None or not fech.dp_validado_em:
        return 'Antes de homologar, registre a validação da assiduidade pelo DP.'
    faltam = fotos_sem_avaliacao(inicio)
    if faltam:
        return f'Ainda há {faltam} foto(s) da Organização de Loja sem avaliação neste mês.'
    inicio, fim, hoje = periodo(f'{inicio:%Y-%m}', hoje)
    linhas, _pessoas = _calculado(inicio, fim, hoje, usar_cache=False)
    n = FechamentoGuardiao.objects.filter(pk=fech.pk, homologado_em__isnull=True).update(
        homologado_por=user, homologado_em=timezone.now(), linhas=linhas)
    return '' if n else 'Este mês já foi homologado.'


def reabrir(inicio):
    """Desfaz a homologação e a validação do DP: o mês volta a ser calculado na hora."""
    from .models import FechamentoGuardiao
    return FechamentoGuardiao.objects.filter(competencia=inicio).delete()[0] > 0


def erro_para_fechar(inicio, hoje=None):
    hoje = hoje or timezone.localdate()
    if not ciclo_novo(inicio):
        return 'O fechamento com homologação vale a partir de dezembro/2026.'
    if hoje.replace(day=1) <= inicio:
        return 'O mês ainda não terminou: o fechamento abre no dia 1º do mês seguinte.'
    return ''
