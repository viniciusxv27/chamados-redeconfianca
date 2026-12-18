from datetime import date, time, timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


def _hhmm(minutos, com_sinal=False):
    """Minutos em HH:MM. Horas de trabalho passam de 24h, então não usa data."""
    minutos = int(minutos or 0)
    sinal = '-' if minutos < 0 else ('+' if com_sinal else '')
    minutos = abs(minutos)
    return f"{sinal}{minutos // 60:02d}:{minutos % 60:02d}"


# ─── Configuração / liga-desliga ─────────────────────────────────────────────

class ConfiguracaoTangerino(models.Model):
    """Chaves de liga-desliga do módulo, editáveis pela tela sem deploy.

    Registro único (id=1). Tudo nasce fechado: o módulo abre só para o grupo
    escolhido e o registro de ponto pelo portal começa desligado, servindo
    apenas como informação até alguém decidir o contrário.
    """

    ativo = models.BooleanField(
        default=True, verbose_name='Ponto ativo',
        help_text='Desmarque para esconder as telas de ponto. '
                  'Superusuários continuam entrando, para poder religar.')
    # Férias liga e desliga sozinha (29/10/2026): desligada, some para todo mundo menos o SUPERADMIN
    # — inclusive para a ADMINISTRAÇÃO, que continua vendo o ponto.
    ferias_ativo = models.BooleanField(
        default=True, db_default=True, verbose_name='Férias ativa',
        help_text='Desmarque para esconder as telas e o popup de férias de todos, menos do SUPERADMIN.')
    restrito_ao_grupo = models.BooleanField(
        default=True, verbose_name='Liberar apenas para o grupo escolhido',
        help_text='Desmarque para liberar o módulo para todo o portal.')
    grupo = models.ForeignKey(
        'communications.CommunicationGroup', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+', verbose_name='Grupo liberado',
        help_text='Grupo de comunicação cujos membros enxergam o módulo.')

    permitir_bater_ponto = models.BooleanField(
        default=False, verbose_name='Permitir bater ponto pelo portal',
        help_text='Desligado, as telas mostram o ponto apenas como informação.')
    exigir_foto = models.BooleanField(
        default=True, verbose_name='Exigir foto ao bater ponto',
        help_text='O Tangerino recusa marcação pela web sem foto nesta empresa.')
    permitir_ponto_atrasado = models.BooleanField(
        default=False, verbose_name='Permitir marcação retroativa pelo portal')

    mostrar_widget_home = models.BooleanField(
        default=True, verbose_name='Mostrar o cartão de ponto na home')
    mostrar_popup_ferias = models.BooleanField(
        default=True, verbose_name='Mostrar o popup de férias')
    bloquear_navegacao_ferias = models.BooleanField(
        default=False, verbose_name='Bloquear o portal para quem está de férias')

    # ── Regras de jornada ───────────────────────────────────────────────────
    # Cada uma tranca a navegação de alguém, então todas nascem desligadas e
    # são ligadas uma a uma, quando o RH pedir.
    bloquear_sem_entrada = models.BooleanField(
        default=False, verbose_name='Bloquear o portal antes da entrada do dia',
        help_text='Quem ainda não registrou a entrada só vê a tela de aviso.')
    bloquear_durante_almoco = models.BooleanField(
        default=False, verbose_name='Bloquear o portal durante o intervalo',
        help_text='Libera de volta assim que a volta do almoço for registrada.')
    bloquear_saida_pendente = models.BooleanField(
        default=False, verbose_name='Bloquear o portal com saída em aberto',
        help_text='Entrada de um dia anterior sem a saída correspondente.')
    avisar_almoco = models.BooleanField(
        default=False, verbose_name='Avisar sobre o intervalo',
        help_text='Popup de almoço esquecido e de intervalo passando do limite.')

    # Ajuste de ponto pelo portal (23/10/2026): o colaborador pede, o setor escolhido pelo SUPERADMIN
    # aprova (ou edita direto o ponto de qualquer um) e a mudança vai para a Sólides. Nasce desligado.
    ajustes_ativo = models.BooleanField(
        default=False, db_default=False, verbose_name='Ajuste de ponto pelo portal',
        help_text='Ligado: o colaborador pede ajuste em /ponto e o setor responsável aprova; '
                  'a mudança é gravada na Sólides.')
    ajustes_setor = models.ForeignKey(
        'users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name='Setor que controla os ajustes',
        help_text='Quem tem este setor como setor principal aprova os pedidos e edita o ponto de qualquer pessoa.')
    # Modelos de escala gravados na Sólides (09/12/2026): criar a escala e trocar a escala das pessoas
    # a partir de uma data. Nasce desligado; o SUPERADMIN liga em /ponto/escala/modelos/.
    escala_solides_ativo = models.BooleanField(
        default=False, db_default=False, verbose_name='Gravar modelos de escala na Sólides',
        help_text='Ligado: o DP cria na Sólides a escala de um modelo e troca a escala das pessoas dele.')

    almoco_minimo_minutos = models.PositiveSmallIntegerField(
        default=60, verbose_name='Duração mínima do intervalo (minutos)',
        help_text='A volta do almoço é recusada antes disso.')
    almoco_maximo_minutos = models.PositiveSmallIntegerField(
        default=65, verbose_name='Intervalo considerado longo (minutos)',
        help_text='Acima disso o portal avisa que o almoço passou da hora.')
    # Por dia da semana (02/12/2026): {"0": {"minimo": 60, "maximo": 65}, …} com 0 = segunda … 6 = domingo.
    # Dia sem valor (ou valor vazio) usa os dois campos acima.
    intervalos_por_dia = models.JSONField(
        null=True, blank=True, verbose_name='Intervalo por dia da semana',
        help_text='Mínimo e longo de cada dia da semana; vazio = usa o geral.')
    lembrete_almoco_hora = models.TimeField(
        default=time(16, 0), verbose_name='Hora do lembrete de almoço',
        help_text='Se não houver saída para o intervalo até esta hora, avisa.')
    entrada_manha_de = models.TimeField(
        default=time(7, 0), verbose_name='Entrada da manhã — de',
        help_text='O lembrete de almoço só vale para quem entrou nesta faixa.')
    entrada_manha_ate = models.TimeField(
        default=time(10, 0), verbose_name='Entrada da manhã — até')

    # ── Sincronização automática ────────────────────────────────────────────
    # Produção roda só gunicorn: não há cron nem worker separado. Quem dispara
    # é a primeira requisição depois da hora marcada, e a corrida entre os 3
    # workers é resolvida por UPDATE condicional (ver tangerino/agendador.py).
    sincronizar_automatico = models.BooleanField(
        default=False, verbose_name='Sincronizar sozinho todo dia',
        help_text='Puxa jornadas, marcações, férias e saldo do Tangerino uma vez por dia.')
    hora_sincronizacao = models.TimeField(
        default=time(7, 0), verbose_name='Hora da sincronização automática',
        help_text='A primeira visita ao portal a partir deste horário dispara.')
    dias_sincronizacao = models.PositiveSmallIntegerField(
        default=30, verbose_name='Dias de ponto para trás',
        help_text='Janela de marcações que a sincronização automática recarrega.')
    ultima_sincronizacao_automatica = models.DateTimeField(
        null=True, blank=True, verbose_name='Última sincronização automática')

    atualizado_em = models.DateTimeField(auto_now=True)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Atualizado por')

    class Meta:
        verbose_name = 'Configuração do Tangerino'
        verbose_name_plural = 'Configuração do Tangerino'

    def __str__(self):
        return 'Configuração do módulo Ponto e Férias'

    DIAS_DA_SEMANA = ('Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo')

    def intervalo_do_dia(self, dia=None):
        """(mínimo, longo) do intervalo no dia da semana de ``dia`` (date/datetime; hoje se None)."""
        if dia is None:
            dia = timezone.localdate()
        minimo, maximo = self.almoco_minimo_minutos, self.almoco_maximo_minutos
        proprio = (self.intervalos_por_dia or {}).get(str(dia.weekday())) or {}
        if proprio.get('minimo'):
            minimo = int(proprio['minimo'])
        if proprio.get('maximo'):
            maximo = int(proprio['maximo'])
        return minimo, maximo

    def intervalos_da_semana(self):
        """Uma linha por dia (segunda a domingo) para a tela de configuração."""
        dados = self.intervalos_por_dia or {}
        return [{'indice': i, 'nome': nome,
                 'minimo': (dados.get(str(i)) or {}).get('minimo') or '',
                 'maximo': (dados.get(str(i)) or {}).get('maximo') or ''}
                for i, nome in enumerate(self.DIAS_DA_SEMANA)]

    def save(self, *args, **kwargs):
        self.pk = 1                       # singleton
        super().save(*args, **kwargs)
        from core.desempenho import esquecer_da_requisicao
        esquecer_da_requisicao('tangerino:configuracao')

    @classmethod
    def get(cls):
        from core.desempenho import memo_da_requisicao

        def _ler():
            obj, _ = cls.objects.get_or_create(pk=1)
            return obj
        return memo_da_requisicao('tangerino:configuracao', _ler)

    def libera(self, user):
        """O usuário enxerga alguma parte do módulo (ponto ou férias)?"""
        return self.libera_ponto(user) or self.libera_ferias(user)

    def libera_ferias(self, user):
        """O usuário enxerga as férias? Desligada, só o SUPERADMIN (para conferir e religar)."""
        if not (user and user.is_authenticated):
            return False
        if user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN':
            return True
        if not self.ferias_ativo:
            return False
        if getattr(user, 'can_manage_rh', lambda: False)():
            return True
        return self._libera_pelo_grupo(user)

    def libera_ponto(self, user):
        """O usuário enxerga o ponto?

        O superusuário é checado ANTES de `ativo` de propósito: a tela que
        religa o módulo vive dentro dele, então desligar com o superusuário
        junto seria uma chave de mão única, sem volta pela interface.
        """
        if not (user and user.is_authenticated):
            return False
        # Quem administra o módulo é checado ANTES de `ativo`, pela mesma razão
        # do superusuário: a tela que religa o módulo vive dentro dele. Sem
        # isso, desligar seria chave de mão única para a ADMINISTRAÇÃO.
        if user.is_superuser or getattr(user, 'can_manage_rh', lambda: False)():
            return True
        if not self.ativo:
            return False
        return self._libera_pelo_grupo(user)

    def _libera_pelo_grupo(self, user):
        # Liberação individual (SUPERADMIN na tela do usuário) fura a restrição
        # de grupo, mas continua respeitando o módulo estar ativo.
        from users.module_access import user_has_module
        if user_has_module(user, 'ponto'):
            return True
        if not self.restrito_ao_grupo:
            return True
        if not self.grupo_id:
            return False
        return user.communication_groups.filter(id=self.grupo_id).exists()


class SincronizacaoTangerino(models.Model):
    """Registro de cada rodada de sincronização, para auditoria na tela admin."""

    class Tipo(models.TextChoices):
        VINCULO = 'VINCULO', 'Vínculo de funcionários'
        PONTO = 'PONTO', 'Marcações de ponto'
        FERIAS = 'FERIAS', 'Lançamentos de férias'
        SALDO = 'SALDO', 'Saldo de banco de horas'
        JORNADA = 'JORNADA', 'Jornadas contratadas'

    tipo = models.CharField(max_length=20, choices=Tipo.choices, default=Tipo.VINCULO)
    executada_em = models.DateTimeField(auto_now_add=True)
    executada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sincronizacoes_tangerino', verbose_name='Executada por')

    casados_cpf = models.PositiveIntegerField(default=0, verbose_name='Casados por CPF')
    casados_nome = models.PositiveIntegerField(default=0, verbose_name='Casados por nome')
    ja_vinculados = models.PositiveIntegerField(default=0, verbose_name='Já vinculados')
    sem_correspondencia = models.PositiveIntegerField(default=0, verbose_name='Sem correspondência')
    criados = models.PositiveIntegerField(default=0, verbose_name='Registros criados')
    atualizados = models.PositiveIntegerField(default=0, verbose_name='Registros atualizados')
    sucesso = models.BooleanField(default=True)
    detalhe = models.TextField(blank=True, verbose_name='Detalhe / erro')

    class Meta:
        verbose_name = 'Sincronização com o Tangerino'
        verbose_name_plural = 'Sincronizações com o Tangerino'
        ordering = ['-executada_em']

    def __str__(self):
        return f"{self.get_tipo_display()} em {self.executada_em:%d/%m/%Y %H:%M}"

    @property
    def total_vinculados(self):
        return self.casados_cpf + self.casados_nome + self.ja_vinculados


# ─── Espelho local dos dados do Tangerino ────────────────────────────────────
# Estas duas tabelas guardam o que a API devolve. Não substituem o Tangerino,
# que continua sendo a fonte oficial — servem para ter histórico no banco,
# permitir relatório/consulta sem depender da API no ar e comparar o que mudou
# entre uma sincronização e outra.

class MarcacaoPonto(models.Model):
    """O dia de ponto de uma pessoa em **uma linha só**.

    A API entrega o dia fatiado em pares entrada/saída; aqui eles são achatados
    em colunas, que é como se lê um cartão de ponto: entrada1/saída1 (manhã),
    entrada2/saída2 (tarde).

    O terceiro par existe porque a realidade tem 0,7% de dias assim — turno que
    vira a madrugada, retorno tarde da noite. Sem ele, essas marcações sumiriam
    em silêncio. E se algum dia aparecer um quarto par, ele vai para
    ``marcacoes_extras`` em vez de ser descartado.

    A chave é (funcionário, dia): ressincronizar o mesmo período atualiza a
    linha em vez de duplicar.
    """

    employee_id = models.IntegerField(db_index=True, verbose_name='ID do funcionário')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='marcacoes_ponto', verbose_name='Usuário do portal')
    nome = models.CharField(max_length=200, blank=True, db_index=True, verbose_name='Nome')
    data = models.DateField(db_index=True, verbose_name='Data')

    entrada1 = models.DateTimeField(null=True, blank=True, verbose_name='Entrada 1')
    saida1 = models.DateTimeField(null=True, blank=True, verbose_name='Saída 1')
    entrada2 = models.DateTimeField(null=True, blank=True, verbose_name='Entrada 2')
    saida2 = models.DateTimeField(null=True, blank=True, verbose_name='Saída 2')
    entrada3 = models.DateTimeField(null=True, blank=True, verbose_name='Entrada 3')
    saida3 = models.DateTimeField(null=True, blank=True, verbose_name='Saída 3')
    marcacoes_extras = models.JSONField(
        default=list, blank=True, verbose_name='Marcações além do 3º par',
        help_text='Rede de segurança: nada é descartado se o dia tiver mais pares.')

    total_segundos = models.PositiveIntegerField(default=0, verbose_name='Trabalhado (segundos)')
    # Quanto a escala contratada previa para esse dia, já sem feriado, férias e
    # abonos. Zero em folga. Guardado por dia porque a escala pode mudar e o
    # previsto de um dia passado tem que continuar sendo o daquele dia.
    previsto_segundos = models.PositiveIntegerField(
        default=0, verbose_name='Previsto (segundos)')
    em_aberto = models.BooleanField(default=False, verbose_name='Tem entrada sem saída')
    plataforma = models.CharField(max_length=30, blank=True, verbose_name='Plataforma')
    editado = models.BooleanField(default=False, verbose_name='Editado no Tangerino')
    tangerino_ids = models.JSONField(default=list, blank=True,
                                     verbose_name='IDs dos pares no Tangerino')
    sincronizado_em = models.DateTimeField(verbose_name='Sincronizado em')

    class Meta:
        verbose_name = 'Ponto do dia (sincronizado)'
        verbose_name_plural = 'Pontos do dia (sincronizados)'
        ordering = ['-data', 'nome']
        constraints = [
            models.UniqueConstraint(fields=['employee_id', 'data'],
                                    name='tangerino_ponto_unico_por_dia'),
        ]
        indexes = [models.Index(fields=['data', 'nome'])]

    def __str__(self):
        return f"{self.nome or self.employee_id} — {self.data:%d/%m/%Y}"

    @property
    def total_hhmm(self):
        s = self.total_segundos or 0
        return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"

    @property
    def horarios(self):
        """Marcações do dia em ordem, já formatadas — para listar na tela."""
        campos = (self.entrada1, self.saida1, self.entrada2,
                  self.saida2, self.entrada3, self.saida3)
        return [d.strftime('%H:%M') for d in campos if d]


class CoberturaPonto(models.Model):
    """Até onde o espelho local já foi buscado no Tangerino, por funcionário.

    A tabela de marcações não consegue responder "este dia não teve batida" ou
    "este dia nunca foi buscado": nos dois casos não existe linha. Sem saber a
    diferença, o relatório de um período antigo acusava falta em dia trabalhado
    — foi o que aconteceu no pedido de 26/02 a 31/08: a sincronização diária só
    volta 30 dias, e 102 dos 135 dias saíram como "não houve nenhuma batida".

    Com esta faixa por pessoa, o relatório sabe o que precisa buscar na API
    (e busca), e o que está fora do que se conhece fica fora da conta em vez de
    virar cobrança.
    """

    employee_id = models.BigIntegerField(unique=True, verbose_name='ID no Tangerino')
    desde = models.DateField(verbose_name='Buscado desde')
    ate = models.DateField(verbose_name='Buscado até')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cobertura do ponto'
        verbose_name_plural = 'Cobertura do ponto'
        ordering = ['employee_id']

    def __str__(self):
        return f'{self.employee_id}: {self.desde:%d/%m/%Y} a {self.ate:%d/%m/%Y}'

    @classmethod
    def mapa(cls, employee_ids=None):
        """{employee_id: (desde, ate)} do que já foi buscado."""
        qs = cls.objects.all()
        if employee_ids is not None:
            qs = qs.filter(employee_id__in=list(employee_ids))
        return {c.employee_id: (c.desde, c.ate) for c in qs}

    @classmethod
    def falta_buscar(cls, employee_ids, inicio, fim):
        """Quem ainda não tem o período inteiro coberto, e de quando até quando.

        Devolve {employee_id: (inicio, fim)} — já unindo o que falta antes e o
        que falta depois num intervalo só, porque a API cobra o mesmo por um
        dia ou por seis meses (é um pedido por pessoa).
        """
        coberto = cls.mapa(employee_ids)
        pendente = {}
        for eid in employee_ids:
            faixa = coberto.get(eid)
            if faixa is None:
                pendente[eid] = (inicio, fim)
                continue
            desde, ate = faixa
            if inicio < desde or fim > ate:
                pendente[eid] = (min(inicio, desde), max(fim, ate))
        return pendente

    @classmethod
    def registrar(cls, employee_ids, inicio, fim):
        """Amplia a faixa conhecida de cada pessoa buscada."""
        atuais = {c.employee_id: c for c in cls.objects.filter(employee_id__in=list(employee_ids))}
        novos, alterados = [], []
        for eid in employee_ids:
            atual = atuais.get(eid)
            if atual is None:
                novos.append(cls(employee_id=eid, desde=inicio, ate=fim))
                continue
            if inicio < atual.desde or fim > atual.ate:
                atual.desde = min(atual.desde, inicio)
                atual.ate = max(atual.ate, fim)
                alterados.append(atual)
        if novos:
            cls.objects.bulk_create(novos, batch_size=500, ignore_conflicts=True)
        if alterados:
            cls.objects.bulk_update(alterados, ['desde', 'ate'], batch_size=500)
        return {'novos': len(novos), 'ampliados': len(alterados)}


class JornadaTrabalho(models.Model):
    """Espelho de uma escala contratada do Tangerino (``/work-schedule/{id}``).

    Guardada localmente porque é a base do "quantas horas deveria ter
    trabalhado": são ~30 escalas para 170 pessoas, e consultar a API a cada
    tela seria caro para um dado que muda uma vez por ano.

    ``horas_por_dia`` usa a numeração do Tangerino (1 = domingo … 7 = sábado);
    dia ausente é folga.
    """

    tangerino_id = models.IntegerField(unique=True, verbose_name='ID no Tangerino')
    nome = models.CharField(max_length=200, blank=True, verbose_name='Nome da escala')
    horas_por_dia = models.JSONField(
        default=dict, blank=True, verbose_name='Segundos previstos por dia da semana')
    segundos_semana = models.PositiveIntegerField(
        default=0, verbose_name='Total previsto na semana (segundos)')
    sincronizado_em = models.DateTimeField(verbose_name='Sincronizado em')

    class Meta:
        verbose_name = 'Jornada contratada (sincronizada)'
        verbose_name_plural = 'Jornadas contratadas (sincronizadas)'
        ordering = ['nome']

    def __str__(self):
        return f"{self.nome or self.tangerino_id} ({self.horas_semana}h/semana)"

    @property
    def horas_semana(self):
        return round((self.segundos_semana or 0) / 3600, 1)

    @property
    def registra_ponto(self):
        """Escala sem nenhuma hora é de quem não bate ponto."""
        return bool(self.segundos_semana)

    def segundos_no_dia(self, dia_tangerino):
        """Aceita a chave como int ou string — o JSON guarda string."""
        grade = self.horas_por_dia or {}
        return grade.get(str(dia_tangerino)) or grade.get(dia_tangerino) or 0

    @property
    def resumo_semana(self):
        """A semana em texto: 'seg 8h · ter 7h20 · … · sáb 4h'."""
        nomes = {1: 'dom', 2: 'seg', 3: 'ter', 4: 'qua', 5: 'qui', 6: 'sex', 7: 'sáb'}
        partes = []
        for dia in range(1, 8):
            segundos = self.segundos_no_dia(dia)
            if not segundos:
                continue
            horas, minutos = divmod(int(segundos) // 60, 60)
            partes.append(f"{nomes[dia]} {horas}h{minutos:02d}" if minutos
                          else f"{nomes[dia]} {horas}h")
        return ' · '.join(partes) or 'sem jornada'


class SaldoHoras(models.Model):
    """Saldo de banco de horas por pessoa, calculado pelo próprio Tangerino.

    O número vem pronto do endpoint deles (``hoursBalanceInMinutes``) em vez de
    ser recalculado aqui: o saldo depende da escala contratada de cada um, que
    a API não expõe. Refazer a conta por fora daria um número diferente do que
    o colaborador vê no app — e num assunto de banco de horas, dois números
    divergentes é pior do que nenhum.

    O saldo é **sempre relativo a um período**: a mesma pessoa tem saldo
    diferente em 30 dias e no ano. Por isso o período fica gravado na linha —
    sem ele o número não significa nada.
    """

    employee_id = models.IntegerField(unique=True, verbose_name='ID do funcionário')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='saldos_horas', verbose_name='Usuário do portal')
    nome = models.CharField(max_length=200, blank=True, db_index=True, verbose_name='Nome')
    email = models.EmailField(blank=True, verbose_name='E-mail no Tangerino')

    saldo_minutos = models.IntegerField(
        default=0, verbose_name='Saldo (minutos)',
        help_text='Positivo = horas a favor do colaborador; negativo = horas devidas.')

    # A conta por trás do saldo. O Tangerino não devolve estes dois números:
    # o previsto vem da escala contratada e o trabalhado, da soma das
    # marcações. Servem para mostrar de onde o saldo veio — o saldo oficial
    # continua sendo `saldo_minutos`, que é o que o colaborador vê no app.
    previsto_minutos = models.IntegerField(
        default=0, verbose_name='Previsto no período (minutos)',
        help_text='Jornada contratada no período, descontados feriados, férias e abonos.')
    trabalhado_minutos = models.IntegerField(
        default=0, verbose_name='Trabalhado no período (minutos)',
        help_text='Soma das marcações registradas no período.')
    # Previsto e trabalhado saem das marcações já espelhadas no banco, que
    # cobrem uma janela menor que o saldo (o histórico inteiro não cabe numa
    # consulta à API). A janela fica gravada para o número não ser lido como
    # se fosse do período todo.
    analise_inicio = models.DateField(
        null=True, blank=True, verbose_name='Previsto/trabalhado — início')
    analise_fim = models.DateField(
        null=True, blank=True, verbose_name='Previsto/trabalhado — fim')

    periodo_inicio = models.DateField(verbose_name='Período — início')
    periodo_fim = models.DateField(verbose_name='Período — fim')
    sincronizado_em = models.DateTimeField(verbose_name='Sincronizado em')

    class Meta:
        verbose_name = 'Saldo de horas (sincronizado)'
        verbose_name_plural = 'Saldos de horas (sincronizados)'
        ordering = ['nome']

    def __str__(self):
        return f"{self.nome or self.employee_id}: {self.saldo_hhmm}"

    @property
    def saldo_hhmm(self):
        """Saldo em +HH:MM / -HH:MM, que é como banco de horas se lê."""
        minutos = self.saldo_minutos or 0
        horas, resto = divmod(abs(minutos), 60)
        return f"{'-' if minutos < 0 else '+'}{horas}:{resto:02d}"

    @property
    def saldo_horas(self):
        return round((self.saldo_minutos or 0) / 60, 2)

    @property
    def previsto_hhmm(self):
        return _hhmm(self.previsto_minutos)

    @property
    def trabalhado_hhmm(self):
        return _hhmm(self.trabalhado_minutos)

    @property
    def diferenca_minutos(self):
        """Trabalhado menos previsto — a conta que dá para conferir na tela.

        Não é o mesmo que ``saldo_minutos``: o saldo oficial do Tangerino
        também considera compensações e acordos que a API não expõe. Quando os
        dois divergem muito, a diferença está aí.
        """
        return (self.trabalhado_minutos or 0) - (self.previsto_minutos or 0)

    @property
    def diferenca_hhmm(self):
        return _hhmm(self.diferenca_minutos, com_sinal=True)

    @property
    def aproveitamento(self):
        """Percentual do previsto que foi de fato trabalhado."""
        if not self.previsto_minutos:
            return None
        return round((self.trabalhado_minutos or 0) / self.previsto_minutos * 100)

    @property
    def tem_analise(self):
        return bool(self.analise_inicio and self.analise_fim)

    @property
    def devedor(self):
        return (self.saldo_minutos or 0) < 0


class FeriasLancamento(models.Model):
    """Um lançamento de FÉRIAS vindo do Tangerino."""

    tangerino_id = models.BigIntegerField(unique=True, verbose_name='ID no Tangerino')
    employee_id = models.IntegerField(db_index=True, verbose_name='ID do funcionário')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='ferias_lancamentos', verbose_name='Usuário do portal')
    nome = models.CharField(max_length=200, blank=True, db_index=True, verbose_name='Nome')

    inicio = models.DateField(db_index=True, verbose_name='Início')
    fim = models.DateField(db_index=True, verbose_name='Fim')
    status = models.CharField(max_length=20, blank=True, verbose_name='Status')
    observacao = models.TextField(blank=True, verbose_name='Observação')
    origem = models.CharField(max_length=40, blank=True, verbose_name='Origem')
    dia_inteiro = models.BooleanField(default=True, verbose_name='Dia inteiro')

    sincronizado_em = models.DateTimeField(auto_now=True, verbose_name='Sincronizado em')

    class Meta:
        verbose_name = 'Férias (sincronizada)'
        verbose_name_plural = 'Férias (sincronizadas)'
        ordering = ['-inicio']

    def __str__(self):
        return f"{self.nome or self.employee_id}: {self.inicio:%d/%m/%Y}–{self.fim:%d/%m/%Y}"

    @property
    def dias(self):
        return max(1, (self.fim - self.inicio).days + 1)


class RegistroPontoPortal(models.Model):
    """Trilha local de cada marcação batida PELO PORTAL.

    O registro oficial é o do Tangerino; isto aqui é só a prova de quem apertou
    o botão daqui, com IP e horário — útil quando alguém questiona a origem de
    uma marcação.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='marcacoes_portal', verbose_name='Usuário')
    employee_id = models.IntegerField(verbose_name='ID no Tangerino')
    momento = models.DateTimeField(verbose_name='Horário registrado')
    criado_em = models.DateTimeField(auto_now_add=True)
    atrasado = models.BooleanField(default=False, verbose_name='Marcação retroativa')
    com_foto = models.BooleanField(default=False, verbose_name='Enviou foto')
    # Guardados para conseguir responder "a foto/localização chegaram?" sem
    # precisar bater outro ponto de teste — foi exatamente o que faltou da
    # primeira vez que a marcação saiu sem foto e sem local.
    foto_url = models.URLField(blank=True, max_length=500, verbose_name='URL da foto no Tangerino')
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    justificativa = models.CharField(max_length=200, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    sucesso = models.BooleanField(default=True)
    retorno = models.TextField(blank=True, verbose_name='Resposta do Tangerino')

    class Meta:
        verbose_name = 'Ponto batido pelo portal'
        verbose_name_plural = 'Pontos batidos pelo portal'
        ordering = ['-criado_em']

    def __str__(self):
        return f"{self.usuario} em {self.momento:%d/%m/%Y %H:%M}"


# ─────────────────────────────────────────────────────────────────────────────
# Isenção de ponto
# ─────────────────────────────────────────────────────────────────────────────
# Grupo de comunicação (/users/manage/groups/) que reúne quem não bate ponto.
# Fica pelo ID porque é ele que identifica o grupo de forma estável: renomear
# o grupo na tela não deve desligar a isenção sem ninguém perceber.
GRUPO_SEM_PONTO_ID = 41          # "Não bate ponto"


def nao_bate_ponto(user):
    """A pessoa está dispensada de bater ponto?

    Quem está no grupo não é bloqueado pela jornada e não é avaliado por
    assiduidade — cobrar marcação de quem não precisa marcar seria zerar a nota
    de alguém por não fazer algo que ninguém pediu.

    Falha para ``False``: na dúvida, a regra normal continua valendo. Uma
    consulta que quebra não pode virar isenção silenciosa para a rede inteira.
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    try:
        return user.communication_groups.filter(pk=GRUPO_SEM_PONTO_ID).exists()
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Escala (montada no portal pelos gerentes)
# ─────────────────────────────────────────────────────────────────────────────
# Diferente da jornada CONTRATADA (JornadaTrabalho, que vem do Tangerino), a
# escala é o planejamento SEMANAL que o gerente da loja monta para a equipe:
# em cada dia, entrada e saída — ou folga. Nada disto vai para o Tangerino; é o
# quadro de horários da loja, visível para o colaborador e para a gestão.

class EscalaConfig(models.Model):
    """Registro único (id=1): quem, além do SUPERADMIN, gere todas as escalas.

    O SUPERADMIN indica aqui os "gestores globais" — pessoas que enxergam e
    editam a escala de qualquer setor, sem serem gerentes de uma loja.
    """
    gestores = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name='escala_gestor_de',
        verbose_name='Gestores globais de escala',
        help_text='Além do SUPERADMIN, enxergam e editam a escala de todos os setores.')
    # Meta de quem não está em grupo de escala (09/12/2026: a carga vai deixar de ser 44h para todos).
    horas_padrao = models.PositiveSmallIntegerField(
        default=44, db_default=44, verbose_name='Carga padrão (h/semana) de quem não está em grupo')
    # Loja que não existe mais (14/12/2026, Jardim Camburi): o setor continua no portal, com o histórico dele, mas
    # some da escala — grupos, contagem de lojas sem escala, horário das lojas e as listas para criar e copiar.
    lojas_fechadas = models.ManyToManyField('users.Sector', blank=True, related_name='+',
                                            verbose_name='Lojas fechadas (fora da escala)')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração de Escala'
        verbose_name_plural = 'Configuração de Escala'

    def __str__(self):
        return 'Configuração de Escala'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Escala(models.Model):
    """A escala de UMA pessoa em UMA semana (segunda a domingo).

    A semana é identificada pela segunda-feira (``semana_inicio``), o que evita
    a ambiguidade de "semana do mês" (começa no dia 1? na primeira segunda?): a
    tela mostra o rótulo amigável, mas o banco guarda a data, que é exata.
    """
    colaborador = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name='escalas', verbose_name='Colaborador')
    semana_inicio = models.DateField(
        db_index=True, verbose_name='Início da semana (segunda-feira)')
    # Pessoa que ainda não está no portal (02/12/2026): entra na escala da semana só pelo nome,
    # sem colaborador. Fica no setor (loja) em que foi adicionada; ponto/pendências não a enxergam.
    nome_avulso = models.CharField(max_length=120, blank=True, default='', db_default='',
                                   verbose_name='Nome (sem cadastro no portal)')
    setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+', verbose_name='Setor (pessoa sem cadastro)')
    # A meta da semana (carga do grupo da pessoa quando a semana foi salva): mudar o grupo depois
    # não muda o "abaixo da carga" das semanas passadas (09/12/2026).
    meta_minutos = models.PositiveIntegerField(null=True, blank=True, verbose_name='Meta da semana (minutos)')

    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='escalas_criadas', verbose_name='Criada por')
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='escalas_atualizadas', verbose_name='Atualizada por')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Escala'
        verbose_name_plural = 'Escalas'
        ordering = ['-semana_inicio', 'colaborador__first_name']
        constraints = [
            models.UniqueConstraint(
                fields=['colaborador', 'semana_inicio'],
                name='escala_unica_por_pessoa_semana'),
        ]

    def __str__(self):
        return f"{self.nome} — semana de {self.semana_inicio:%d/%m/%Y}"

    @property
    def avulsa(self):
        """Pessoa sem cadastro no portal (só o nome)."""
        return self.colaborador_id is None

    @property
    def nome(self):
        if self.colaborador_id:
            return self.colaborador.get_full_name() or self.colaborador.username
        return self.nome_avulso or '(sem nome)'


# Jornada semanal da CLT usada como meta na tela da escala.
HORAS_SEMANAIS = 44


def minutos_do_dia(entrada, saida_almoco, volta_almoco, saida, folga=False):
    """Minutos entre os horários informados, descontando o intervalo do almoço.

    Aceita a escala pela metade: quem só preencheu entrada e saída tem o dia
    inteiro contado; quem preencheu o almoço tem os dois turnos somados. Falta
    de par (entrada sem saída) simplesmente não conta — é escala incompleta,
    não erro.
    """
    if folga:
        return 0

    def intervalo(ini, fim):
        if not ini or not fim:
            return 0
        i = ini.hour * 60 + ini.minute
        f = fim.hour * 60 + fim.minute
        if f < i:                      # virou a meia-noite
            f += 24 * 60
        return f - i

    if saida_almoco and volta_almoco:
        return intervalo(entrada, saida_almoco) + intervalo(volta_almoco, saida)
    return intervalo(entrada, saida)


class EscalaDia(models.Model):
    """Um dia da escala: entrada e saída, ou folga."""
    escala = models.ForeignKey(
        Escala, on_delete=models.CASCADE, related_name='dias', verbose_name='Escala')
    data = models.DateField(verbose_name='Dia')
    entrada = models.TimeField(null=True, blank=True, verbose_name='Entrada')
    saida_almoco = models.TimeField(
        null=True, blank=True, verbose_name='Saída para o almoço')
    volta_almoco = models.TimeField(
        null=True, blank=True, verbose_name='Volta do almoço')
    saida = models.TimeField(null=True, blank=True, verbose_name='Saída')
    folga = models.BooleanField(default=False, verbose_name='Folga')
    # Feriado conta como a folga (sem horas, sem cobrança de batida), mas aparece como feriado.
    feriado = models.BooleanField(default=False, db_default=False, verbose_name='Feriado')
    observacao = models.CharField(
        max_length=120, blank=True, default='', verbose_name='Observação')

    class Meta:
        verbose_name = 'Dia da escala'
        verbose_name_plural = 'Dias da escala'
        ordering = ['data']
        constraints = [
            models.UniqueConstraint(fields=['escala', 'data'], name='escala_dia_unico'),
        ]

    def __str__(self):
        if self.feriado:
            return f"{self.data:%d/%m}: feriado"
        if self.folga:
            return f"{self.data:%d/%m}: folga"
        if self.entrada and self.saida:
            return f"{self.data:%d/%m}: {self.entrada:%H:%M}–{self.saida:%H:%M}"
        return f"{self.data:%d/%m}"

    @property
    def preenchido(self):
        """Tem algo que valha a pena guardar (folga ou algum horário)."""
        return bool(self.folga or self.feriado or self.entrada or self.saida
                    or self.saida_almoco or self.volta_almoco or self.observacao)

    @property
    def minutos(self):
        """Minutos trabalhados no dia, já descontado o almoço.

        Turno que vira a meia-noite conta certo: a saída menor que a entrada é
        lida como do dia seguinte, não como número negativo.
        """
        return minutos_do_dia(self.entrada, self.saida_almoco,
                              self.volta_almoco, self.saida, self.folga or self.feriado)

    @property
    def tipo(self):
        return 'FERIADO' if self.feriado else ('FOLGA' if self.folga else 'TRABALHO')

    @property
    def horas(self):
        return self.minutos / 60


class AnalisePontoConfig(models.Model):
    """Quem recebe a análise das divergências do ponto pelo WhatsApp, e quando.

    Registro único (id=1). **Nasce desligada**: mensagem automática para o
    WhatsApp de gente de verdade só começa a sair quando alguém liga aqui.

    Três cadências, cada uma com o seu recorte:

    - diária, todo dia, sobre o dia anterior;
    - semanal, toda segunda-feira, sobre a semana passada (segunda a domingo);
    - mensal, no último dia útil do mês, sobre o mês corrente.

    O envio é de quem o SUPERADMIN escolher em ``destinatarios`` — cada um
    recebe no telefone do próprio cadastro.
    """

    ativo = models.BooleanField(
        'Análise ligada', default=False,
        help_text='Desligada, nada é enviado. Ligue só quando os destinatários estiverem certos.')
    diario = models.BooleanField('Todo dia (dia anterior)', default=True)
    semanal = models.BooleanField('Toda segunda (semana anterior)', default=True)
    mensal = models.BooleanField('No último dia útil (mês corrente)', default=True)
    hora_envio = models.TimeField(
        'Horário do envio', default=time(8, 0),
        help_text='Depois da sincronização diária: a análise lê o que já foi sincronizado.')
    somente_com_pendencia = models.BooleanField(
        'Só enviar quando houver divergência', default=True,
        help_text='Desligado, manda mesmo em dia sem nenhuma pendência (o "tudo certo").')
    destinatarios = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name='analises_de_ponto',
        verbose_name='Quem recebe',
        help_text='Recebem no WhatsApp do cadastro (campo Telefone). Sem telefone, não sai.')
    ultimo_envio = models.DateTimeField(null=True, blank=True, verbose_name='Última rodada automática')
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Atualizada por')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Análise de ponto no WhatsApp'
        verbose_name_plural = 'Análise de ponto no WhatsApp'

    def __str__(self):
        return 'Análise de ponto no WhatsApp'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class EnvioAnalisePonto(models.Model):
    """Uma análise mandada (ou tentada) para uma pessoa — no máximo uma por tipo e período.

    A linha é gravada ANTES do envio, e a trava única do banco é o que garante
    que três workers do gunicorn não mandem a mesma análise três vezes.
    """

    class Tipo(models.TextChoices):
        DIARIO = 'DIARIO', 'Diária (dia anterior)'
        SEMANAL = 'SEMANAL', 'Semanal (semana anterior)'
        MENSAL = 'MENSAL', 'Mensal (mês corrente)'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='envios_analise_ponto',
        verbose_name='Destinatário')
    tipo = models.CharField(max_length=10, choices=Tipo.choices, verbose_name='Cadência')
    periodo_inicio = models.DateField(verbose_name='Início do período')
    periodo_fim = models.DateField(verbose_name='Fim do período')
    enviado = models.BooleanField(default=False, verbose_name='Enviado')
    detalhe = models.CharField(max_length=255, blank=True, verbose_name='Retorno do envio')
    pessoas = models.PositiveIntegerField(default=0, verbose_name='Pessoas com divergência')
    dias = models.PositiveIntegerField(default=0, verbose_name='Dias com divergência')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Envio da análise de ponto'
        verbose_name_plural = 'Envios da análise de ponto'
        ordering = ['-criado_em']
        constraints = [
            models.UniqueConstraint(fields=['user', 'tipo', 'periodo_fim'],
                                    name='tangerino_analise_uma_por_periodo'),
        ]

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.user} · {self.periodo_fim:%d/%m/%Y}'



# ─── Ajuste de ponto pelo portal ─────────────────────────────────────────────

class SolicitacaoAjustePonto(models.Model):
    """Pedido de ajuste do ponto (ou edição direta do setor responsável), com o que foi para a Sólides.

    Cada pedido é uma operação na Sólides: alterar o horário de uma batida, incluir uma
    batida esquecida ou remover um par entrada/saída. ``punch_id`` é o id da marcação na
    API de ponto, procurado pelo horário antigo na hora de aplicar.
    """

    ALTERAR, INCLUIR, EXCLUIR = 'ALTERAR', 'INCLUIR', 'EXCLUIR'
    TIPOS = [(ALTERAR, 'Alterar horário'), (INCLUIR, 'Incluir batida'), (EXCLUIR, 'Remover par entrada/saída')]
    PENDENTE, APLICADA, RECUSADA, ERRO, CANCELADA = 'PENDENTE', 'APLICADA', 'RECUSADA', 'ERRO', 'CANCELADA'
    STATUS = [(PENDENTE, 'Aguardando aprovação'), (APLICADA, 'Aplicada na Sólides'), (RECUSADA, 'Recusada'),
              (ERRO, 'Aprovada, mas a Sólides recusou'), (CANCELADA, 'Cancelada')]

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ajustes_de_ponto',
                                verbose_name='De quem é o ponto')
    employee_id = models.BigIntegerField(verbose_name='Funcionário no Tangerino')
    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name='+', verbose_name='Quem pediu')
    direto = models.BooleanField(default=False, verbose_name='Editado direto pelo setor responsável')
    tipo = models.CharField(max_length=10, choices=TIPOS)
    dia = models.DateField(db_index=True)
    horario_antigo = models.DateTimeField(null=True, blank=True, help_text='A batida que muda ou sai.')
    horario_novo = models.DateTimeField(null=True, blank=True, help_text='O horário certo (alterar/incluir).')
    justificativa_id = models.BigIntegerField(null=True, blank=True)
    justificativa_texto = models.CharField(max_length=200, blank=True)
    motivo = models.TextField(max_length=1000)
    status = models.CharField(max_length=10, choices=STATUS, default=PENDENTE, db_index=True)
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    decidido_em = models.DateTimeField(null=True, blank=True)
    resposta = models.TextField(max_length=1000, blank=True, help_text='Motivo da recusa.')
    punch_id = models.BigIntegerField(null=True, blank=True)
    retorno_solides = models.TextField(blank=True)
    aplicada_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)
    # 09/12/2026: ajuste gravado sozinho quando o DP aprova a solicitação em /ponto/solicitacoes/<id>/.
    origem_dp = models.ForeignKey('solicitacoes_dp.Solicitacao', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='ajustes_solides', verbose_name='Solicitação ao DP')

    class Meta:
        ordering = ['-criado_em']
        verbose_name = 'Ajuste de ponto'
        verbose_name_plural = 'Ajustes de ponto'

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.usuario} · {self.dia:%d/%m/%Y}'

    @property
    def resumo(self):
        from django.utils import timezone
        antigo = timezone.localtime(self.horario_antigo).strftime('%H:%M') if self.horario_antigo else ''
        novo = timezone.localtime(self.horario_novo).strftime('%H:%M') if self.horario_novo else ''
        if self.tipo == self.ALTERAR:
            return f'{antigo} → {novo}'
        if self.tipo == self.INCLUIR:
            return f'incluir {novo}'
        return f'remover o par que começa às {antigo}'


# ─── Alerta semanal de faltas (DP + gestor de cada loja) ─────────────────────

class AlertaFaltasConfig(models.Model):
    """O alerta semanal de faltas: o DP recebe o geral, o gestor de cada loja recebe a equipe dele.

    Registro único (id=1). **Nasce desligado**: manda WhatsApp para gente de verdade.
    Falta é o dia previsto sem batida nenhuma (a mesma regra do relatório,
    ``tangerino/pendencias.py``): folga, feriado, férias e atestado não entram.
    O período é sempre a última semana fechada, de segunda a domingo.
    """

    DIAS = [(0, 'Segunda-feira'), (4, 'Sexta-feira'), (6, 'Domingo')]
    ORIENTACAO_PADRAO = ('Por favor, entre em contato com o DP para verificarmos cada situação '
                         'e alinharmos os próximos passos.')

    ativo = models.BooleanField('Alerta ligado', default=False, db_default=False,
                                help_text='Desligado, nada sai sozinho (a prévia e o envio manual continuam).')
    dia_semana = models.PositiveSmallIntegerField('Dia do envio', choices=DIAS, default=0, db_default=0)
    hora_envio = models.TimeField('Horário', default=time(9, 0), db_default=time(9, 0))
    gerentes = models.BooleanField('Avisar o gestor de cada loja (WhatsApp do cadastro)', default=True,
                                   db_default=True)
    grupo_da_loja = models.BooleanField('Mandar também no grupo de gestão da loja', default=False,
                                        db_default=False,
                                        help_text='O mesmo grupo da cobrança dos cursos (Cursos → grupos por loja).')
    orientacao = models.TextField('Orientação no fim da mensagem do gestor', blank=True,
                                  default=ORIENTACAO_PADRAO, db_default=ORIENTACAO_PADRAO)
    dp = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='alertas_faltas_dp',
                                verbose_name='Quem recebe o geral (DP)',
                                help_text='Recebem todas as lojas numa mensagem só, no WhatsApp do cadastro.')
    ultimo_envio = models.DateTimeField(null=True, blank=True, verbose_name='Última rodada automática')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Alerta semanal de faltas'
        verbose_name_plural = 'Alerta semanal de faltas'

    def __str__(self):
        return 'Alerta semanal de faltas'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class EnvioAlertaFaltas(models.Model):
    """Um alerta mandado (ou tentado): para o DP, para um gestor ou para o grupo de uma loja.

    ``chave`` é única por destino e semana e é gravada ANTES do envio: workers e rodadas
    repetidas não mandam a mesma semana duas vezes.
    """

    DP, GERENTE, GRUPO = 'DP', 'GERENTE', 'GRUPO'
    DESTINOS = [(DP, 'DP (geral)'), (GERENTE, 'Gestor da loja'), (GRUPO, 'Grupo da loja')]

    chave = models.CharField(max_length=120, unique=True)
    destino = models.CharField(max_length=10, choices=DESTINOS)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Pessoa')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Loja')
    periodo_inicio = models.DateField()
    periodo_fim = models.DateField(db_index=True)
    faltas = models.PositiveIntegerField(default=0)
    pessoas = models.PositiveIntegerField(default=0)
    enviado = models.BooleanField(default=False)
    manual = models.BooleanField(default=False)
    detalhe = models.CharField(max_length=255, blank=True, default='')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-criado_em']
        verbose_name = 'Envio do alerta de faltas'
        verbose_name_plural = 'Envios do alerta de faltas'

    def __str__(self):
        return f'{self.get_destino_display()} · {self.loja or self.user} · {self.periodo_fim:%d/%m/%Y}'


# ─── Modelos de escala (09/12/2026) ──────────────────────────────────────────
# Pedido: "um novo campo, diretamente ligado à Sólides para criação de modelos de escala, podendo criar modelos
# pré-definidos e definindo as pessoas que vão ter aquela escala; quando o coordenador for mexer em /ponto/escala
# já deve estar pré-definido o modelo e ele só altera se quiser; se alterar, deve informar o Departamento Pessoal
# (o setor que edita o ponto na Sólides); a escala deve ter todas as opções que a Sólides oferece."
# As opções são as da escala da Sólides (``/work-schedule``): até 3 turnos por dia, o intervalo principal,
# intervalo pré-assinalado, ignorar feriado, intrajornada na folha, padrão da empresa e inativa.

class ModeloEscala(models.Model):
    """Um grupo de escala (antes "modelo"): a semana de horários e folgas de um grupo de pessoas de uma loja.

    Desde 09/12/2026 cada grupo é de uma loja (``setor``); todos do grupo folgam nos mesmos dias e a carga
    da semana do grupo é a meta de horas de quem está nele. Grupo sem loja = molde importado da Sólides.
    """

    ORIGENS = [('portal', 'Criado no portal'), ('solides', 'Importado da Sólides')]

    nome = models.CharField(max_length=120, verbose_name='Nome do grupo')
    setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, db_index=True,
                              related_name='grupos_escala', verbose_name='Loja')
    descricao = models.CharField(max_length=300, blank=True, default='', db_default='', verbose_name='Para quem é')
    origem = models.CharField(max_length=10, choices=ORIGENS, default='portal', db_default='portal')
    tangerino_id = models.BigIntegerField(null=True, blank=True, db_index=True,
                                          verbose_name='Escala correspondente na Sólides',
                                          help_text='O id da escala (work-schedule) na Sólides que tem estes horários.')
    # Opções da escala na Sólides (mesmos nomes da API, traduzidos).
    padrao_empresa = models.BooleanField(default=False, db_default=False, verbose_name='Escala padrão da empresa')
    ignorar_feriado = models.BooleanField(default=False, db_default=False, verbose_name='Ignorar feriados')
    intervalo_pre_assinalado = models.BooleanField(default=False, db_default=False,
                                                   verbose_name='Intervalo pré-assinalado')
    intrajornada_na_folha = models.BooleanField(default=False, db_default=False,
                                                verbose_name='Mostrar intrajornada na folha de ponto')
    inativo = models.BooleanField(default=False, db_default=False, verbose_name='Inativo')
    # Cor que identifica o grupo na escala (10/12/2026); vazio = cor automática pela paleta.
    cor = models.CharField(max_length=7, blank=True, default='', db_default='', verbose_name='Cor')
    # Revezamento (10/12/2026): até 4 semanas diferentes, uma depois da outra, para intercalar as folgas.
    # ``ciclo_inicio`` é a segunda-feira em que vale a semana 1; vazio = REFERENCIA_CICLO.
    semanas = models.PositiveSmallIntegerField(default=1, db_default=1, verbose_name='Semanas do revezamento')
    ciclo_inicio = models.DateField(null=True, blank=True, verbose_name='Segunda-feira da semana 1')
    # O que o gerente da loja pode mexer neste grupo (11/12/2026). Pedido: "Liberar para gerentes verem a escala
    # e poder editar o que o coordenador colocar como livre para edição do Gerente". Quem edita o grupo inteiro
    # (coordenador, DP, SUPERADMIN) marca; o gerente da loja do grupo edita só a parte liberada.
    gerente_horarios = models.BooleanField(default=False, db_default=False,
                                           verbose_name='Gerente edita horários e folgas')
    gerente_pessoas = models.BooleanField(default=False, db_default=False, verbose_name='Gerente edita as pessoas')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    # Aprovação da Diretoria (10/12/2026): todo grupo nasce pendente (os que já existiam também, pela migração);
    # mudar os horários ou a loja de um grupo aprovado, ou salvar de novo um recusado, volta para pendente.
    # Pendente continua valendo na escala; só não vai para a Sólides (tangerino/aprovacao_escala.py).
    PENDENTE, APROVADA, RECUSADA = 'PENDENTE', 'APROVADA', 'RECUSADA'
    APROVACOES = [(PENDENTE, 'Aguardando a Diretoria'), (APROVADA, 'Aprovado pela Diretoria'),
                  (RECUSADA, 'Recusado pela Diretoria')]
    aprovacao = models.CharField(max_length=10, choices=APROVACOES, default=PENDENTE, db_default=PENDENTE,
                                 db_index=True, verbose_name='Aprovação da Diretoria')
    aprovacao_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    aprovacao_em = models.DateTimeField(null=True, blank=True)
    aprovacao_motivo = models.CharField(max_length=300, blank=True, default='', db_default='',
                                        verbose_name='Motivo da recusa')

    MAX_SEMANAS = 4
    REFERENCIA_CICLO = date(2026, 1, 5)  # uma segunda-feira qualquer

    class Meta:
        verbose_name = 'Grupo de escala'
        verbose_name_plural = 'Grupos de escala'
        ordering = ['inativo', 'setor__name', 'nome']

    def __str__(self):
        return self.nome

    @property
    def cor_exibida(self):
        from .modelos_escala import PALETA
        return self.cor or PALETA[(self.pk or 0) % len(PALETA)]

    @property
    def n_semanas(self):
        return max(1, min(self.semanas or 1, self.MAX_SEMANAS))

    def semana_do_ciclo(self, data):
        """Em qual semana do revezamento (1..n) cai ``data``; grupo de uma semana = sempre 1."""
        n = self.n_semanas
        if n == 1:
            return 1
        base = self.ciclo_inicio or self.REFERENCIA_CICLO
        base = base - timedelta(days=base.weekday())
        segunda = data - timedelta(days=data.weekday())
        return ((segunda - base).days // 7) % n + 1

    def dias_por_semana(self, semana=1):
        """{0..6 (segunda..domingo): ModeloEscalaDia} da semana ``semana`` do revezamento — dia sem linha é folga."""
        return {d.dia_semana: d for d in self.dias.all() if (d.semana or 1) == semana}

    def dias_da_data(self, data):
        return self.dias_por_semana(self.semana_do_ciclo(data))

    def minutos_da_semana(self, semana=1):
        return sum(d.minutos for d in self.dias.all() if (d.semana or 1) == semana)

    def minutos_na_data(self, data):
        """Carga da semana do revezamento em que ``data`` cai (é a meta daquela semana)."""
        return self.minutos_da_semana(self.semana_do_ciclo(data))

    @property
    def minutos_semana(self):
        """Carga do grupo: a da semana, ou a média das semanas do revezamento."""
        n = self.n_semanas
        return round(sum(self.minutos_da_semana(s) for s in range(1, n + 1)) / n)

    @property
    def horas_semana(self):
        return self.minutos_semana / 60


class ModeloEscalaDia(models.Model):
    """Um dia da semana do modelo: até três turnos (como na Sólides) e o intervalo principal."""

    DIAS = [(0, 'Segunda'), (1, 'Terça'), (2, 'Quarta'), (3, 'Quinta'), (4, 'Sexta'), (5, 'Sábado'), (6, 'Domingo')]

    modelo = models.ForeignKey(ModeloEscala, on_delete=models.CASCADE, related_name='dias')
    semana = models.PositiveSmallIntegerField(default=1, db_default=1)  # 1..4 do revezamento (10/12/2026)
    dia_semana = models.PositiveSmallIntegerField(choices=DIAS)
    folga = models.BooleanField(default=False, db_default=False)
    # Marca de feriado no dia (11/12/2026), "igual o da folga, mas para feriado, afim de identificar": só
    # identifica; o dia segue com o horário (ou a folga) que tiver.
    feriado = models.BooleanField(default=False, db_default=False)
    entrada1 = models.TimeField(null=True, blank=True, verbose_name='Entrada (1º turno)')
    saida1 = models.TimeField(null=True, blank=True, verbose_name='Saída (1º turno)')
    entrada2 = models.TimeField(null=True, blank=True, verbose_name='Entrada (2º turno)')
    saida2 = models.TimeField(null=True, blank=True, verbose_name='Saída (2º turno)')
    entrada3 = models.TimeField(null=True, blank=True, verbose_name='Entrada (3º turno)')
    saida3 = models.TimeField(null=True, blank=True, verbose_name='Saída (3º turno)')
    intervalo_inicio = models.TimeField(null=True, blank=True, verbose_name='Início do intervalo principal')
    intervalo_fim = models.TimeField(null=True, blank=True, verbose_name='Fim do intervalo principal')
    pre_assinalado_1_2 = models.BooleanField(default=False, db_default=False,
                                             verbose_name='Intervalo entre o 1º e o 2º turno é pré-assinalado')
    pre_assinalado_2_3 = models.BooleanField(default=False, db_default=False,
                                             verbose_name='Intervalo entre o 2º e o 3º turno é pré-assinalado')

    class Meta:
        verbose_name = 'Dia do modelo de escala'
        verbose_name_plural = 'Dias do modelo de escala'
        ordering = ['semana', 'dia_semana']
        constraints = [models.UniqueConstraint(fields=['modelo', 'semana', 'dia_semana'],
                                               name='modelo_escala_semana_dia_unico')]

    def turnos(self):
        return [(a, b) for a, b in ((self.entrada1, self.saida1), (self.entrada2, self.saida2),
                                    (self.entrada3, self.saida3)) if a and b]

    @property
    def minutos(self):
        if self.folga:
            return 0
        total = 0
        for a, b in self.turnos():
            i, f = a.hour * 60 + a.minute, b.hour * 60 + b.minute
            total += (f + 24 * 60 - i) if f < i else (f - i)
        # O intervalo principal (almoço com horário fixo dentro de um turno) não é trabalhado (09/12/2026).
        ii, fi = self.intervalo_inicio, self.intervalo_fim
        if ii and fi and fi > ii and any(a <= ii and fi <= b for a, b in self.turnos() if b > a):
            total -= (fi.hour * 60 + fi.minute) - (ii.hour * 60 + ii.minute)
        return total

    def para_escala(self):
        """Os quatro horários da grade da /ponto/escala/ (entrada, saída e volta do almoço, saída)."""
        turnos = self.turnos()
        if self.folga or not turnos:
            return {'folga': True, 'entrada': None, 'saida_almoco': None, 'volta_almoco': None, 'saida': None}
        if len(turnos) == 1:
            ii, fi = self.intervalo_inicio, self.intervalo_fim
            dentro = bool(ii and fi and turnos[0][0] <= ii < fi <= turnos[0][1])
            return {'folga': False, 'entrada': turnos[0][0], 'saida_almoco': ii if dentro else None,
                    'volta_almoco': fi if dentro else None, 'saida': turnos[0][1]}
        # Dois turnos (ou três): o almoço é o intervalo entre o 1º e o 2º; a saída é a do último turno.
        return {'folga': False, 'entrada': turnos[0][0], 'saida_almoco': turnos[0][1], 'volta_almoco': turnos[1][0],
                'saida': turnos[-1][1]}


class ModeloEscalaPessoa(models.Model):
    """Quem segue cada modelo (uma pessoa, um modelo)."""

    colaborador = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                       related_name='modelo_escala')
    modelo = models.ForeignKey(ModeloEscala, on_delete=models.CASCADE, related_name='pessoas')
    definido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    definido_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Pessoa no modelo de escala'
        verbose_name_plural = 'Pessoas nos modelos de escala'

    def __str__(self):
        return f'{self.colaborador} → {self.modelo}'


class PedidoEscalaDP(models.Model):
    """A escala da semana saiu do modelo: o Departamento Pessoal ajusta na Sólides e marca como feito.

    Um pedido por pessoa e semana (atualizado se a escala for salva de novo). Se a escala voltar a ser
    igual ao modelo antes de o DP mexer, o pedido é cancelado sozinho.
    """

    PENDENTE, FEITO, CANCELADO = 'PENDENTE', 'FEITO', 'CANCELADO'
    STATUS = [(PENDENTE, 'Aguardando o DP'), (FEITO, 'Ajustado na Sólides'), (CANCELADO, 'Cancelado')]

    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    related_name='pedidos_escala_dp')
    semana_inicio = models.DateField(db_index=True)
    modelo = models.ForeignKey(ModeloEscala, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    modelo_nome = models.CharField(max_length=120, blank=True, default='', db_default='')
    diferencas = models.JSONField(default=list, blank=True,
                                  help_text='[{"dia": "seg 08/12", "modelo": "08:00–17:00", "escala": "Folga"}]')
    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name='+')
    status = models.CharField(max_length=10, choices=STATUS, default=PENDENTE, db_default=PENDENTE, db_index=True)
    atendido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    atendido_em = models.DateTimeField(null=True, blank=True)
    observacao = models.CharField(max_length=500, blank=True, default='', db_default='')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Pedido ao DP (escala fora do modelo)'
        verbose_name_plural = 'Pedidos ao DP (escala fora do modelo)'
        ordering = ['status', '-atualizado_em']
        constraints = [models.UniqueConstraint(fields=['colaborador', 'semana_inicio'],
                                               name='pedido_escala_dp_unico')]

    def __str__(self):
        return f'{self.colaborador} · semana de {self.semana_inicio:%d/%m/%Y} · {self.get_status_display()}'


class EnvioEscalaSolides(models.Model):
    """Cada gravação de escala feita pelo portal na Sólides, com o que foi mandado e o que voltou."""

    CRIAR, TROCAR = 'CRIAR_ESCALA', 'TROCAR_ESCALA'
    TIPOS = [(CRIAR, 'Criou a escala na Sólides'), (TROCAR, 'Trocou a escala da pessoa na Sólides')]

    tipo = models.CharField(max_length=15, choices=TIPOS)
    modelo = models.ForeignKey(ModeloEscala, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='envios_solides')
    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    tangerino_escala_id = models.BigIntegerField(null=True, blank=True)
    inicio = models.DateField(null=True, blank=True, help_text='A partir de quando vale a troca de escala.')
    ok = models.BooleanField(default=False, db_default=False)
    enviado = models.JSONField(default=dict, blank=True)
    resposta = models.TextField(blank=True, default='', db_default='')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Envio de escala para a Sólides'
        verbose_name_plural = 'Envios de escala para a Sólides'
        ordering = ['-criado_em']

    def __str__(self):
        return f'{self.get_tipo_display()} · {"ok" if self.ok else "erro"} · {self.criado_em:%d/%m/%Y %H:%M}'


class AcessoEscala(models.Model):
    """O que o SUPERADMIN liberou para uma pessoa na Escala (09/12/2026).

    ``permissoes`` é a lista de chaves "área.ação" (``AREAS`` × ``ACOES``; editar inclui ver).
    ``alcance`` REDE = todas as lojas; LOJAS = só as marcadas em ``lojas`` (nenhuma marcada = nenhuma).
    Gerente, coordenador, gestores globais e DP têm acesso automático (``tangerino.escala.lojas_permitidas``).
    """

    AREAS = [('semana', 'Escala da semana'), ('grupos', 'Grupos de escala'), ('pedidos', 'Pedidos ao DP'),
             ('solides', 'Envio para a Sólides')]
    ACOES = [('ver', 'Ver'), ('editar', 'Editar')]
    LOJAS, REDE = 'LOJAS', 'REDE'
    ALCANCES = [(LOJAS, 'Lojas escolhidas'), (REDE, 'Rede toda')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='acesso_escala',
                                verbose_name='Pessoa')
    ativo = models.BooleanField(default=True, db_default=True)
    permissoes = models.JSONField(default=list, blank=True)
    alcance = models.CharField(max_length=5, choices=ALCANCES, default=LOJAS, db_default=LOJAS)
    lojas = models.ManyToManyField('users.Sector', blank=True, related_name='+')
    observacao = models.CharField(max_length=200, blank=True, default='', db_default='')
    concedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Acesso à Escala'
        verbose_name_plural = 'Acessos à Escala'

    def __str__(self):
        return f'{self.user} · {len(self.permissoes or [])} permissão(ões)'


class HorarioLoja(models.Model):
    """Horário de funcionamento da loja, para encaixar os grupos e alertar a loja descoberta (10/12/2026).

    Loja de rua trabalha em horário único; loja de shopping, em dois turnos (abertura e fechamento).
    """
    RUA = 'RUA'
    SHOPPING = 'SHOPPING'
    TIPOS = [(RUA, 'Loja de rua (horário único)'), (SHOPPING, 'Loja de shopping (2 turnos)')]

    setor = models.OneToOneField('users.Sector', on_delete=models.CASCADE, related_name='horario_escala',
                                 verbose_name='Loja')
    tipo = models.CharField(max_length=10, choices=TIPOS, default=RUA, verbose_name='Tipo de loja')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Horário da loja'
        verbose_name_plural = 'Horários das lojas'

    def __str__(self):
        return f'{self.setor} ({self.get_tipo_display()})'


class HorarioLojaDia(models.Model):
    horario = models.ForeignKey(HorarioLoja, on_delete=models.CASCADE, related_name='dias')
    dia_semana = models.PositiveSmallIntegerField(choices=ModeloEscalaDia.DIAS)
    fechada = models.BooleanField(default=False)
    abre = models.TimeField(null=True, blank=True)
    fecha = models.TimeField(null=True, blank=True)

    class Meta:
        ordering = ['dia_semana']
        constraints = [models.UniqueConstraint(fields=['horario', 'dia_semana'], name='horario_loja_dia_unico')]


class SinalizacaoEscala(models.Model):
    """O DP aponta uma irregularidade na escala de uma loja numa semana; a loja marca quando corrigir."""
    setor = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='+', verbose_name='Loja')
    semana_inicio = models.DateField(db_index=True)
    texto = models.TextField(verbose_name='O que corrigir')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    corrigida_em = models.DateTimeField(null=True, blank=True)
    corrigida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')

    class Meta:
        verbose_name = 'Sinalização do DP na escala'
        verbose_name_plural = 'Sinalizações do DP na escala'
        ordering = ['-criado_em']

    def __str__(self):
        return f'{self.setor} — semana de {self.semana_inicio:%d/%m}'


# ─── Programação de Férias do DP (planilha do Domínio) ───────────────────────
# Desde 18/12/2026 o /ferias/ é alimentado pela planilha "Programação de Férias" que a contabilidade
# exporta do Domínio: é o número do DP (direito com faltas, gozados, limite p/ gozo, gozo programado),
# no lugar da aproximação da CLT feita a partir da admissão. Cada importação substitui a foto anterior;
# o vínculo feito à mão (nome + admissão → usuário) sobrevive em FeriasPlanilhaVinculo.
# Regras em tangerino/ferias_planilha.py.

class ImportacaoFeriasPlanilha(models.Model):
    """Cada subida da planilha (quem, quando, arquivo e o que entrou). O arquivo em si não é guardado."""
    criada_em = models.DateTimeField(auto_now_add=True, db_index=True)
    criada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name='Importada por')
    arquivo_nome = models.CharField(max_length=255, blank=True, verbose_name='Arquivo')
    arquivo_tamanho = models.PositiveIntegerField(default=0, verbose_name='Tamanho (bytes)')
    arquivo_sha256 = models.CharField(max_length=64, blank=True, verbose_name='SHA-256 do arquivo')
    pessoas = models.PositiveIntegerField(default=0)
    periodos = models.PositiveIntegerField(default=0, verbose_name='Períodos aquisitivos')
    vinculados = models.PositiveIntegerField(default=0, verbose_name='Ligados a um usuário')
    a_vincular = models.PositiveIntegerField(default=0, verbose_name='A vincular')
    com_gozo_programado = models.PositiveIntegerField(default=0, verbose_name='Com gozo programado')
    avisos = models.JSONField(default=list, blank=True, verbose_name='Avisos da leitura')

    class Meta:
        verbose_name = 'Importação da Programação de Férias'
        verbose_name_plural = 'Importações da Programação de Férias'
        ordering = ['-criada_em', '-id']

    def __str__(self):
        return f'{self.arquivo_nome or "planilha"} em {timezone.localtime(self.criada_em):%d/%m/%Y %H:%M}'


class FeriasPlanilhaPessoa(models.Model):
    """Uma pessoa da última planilha importada, com os períodos aquisitivos dela."""

    class Origem(models.TextChoices):
        NOME = 'NOME', 'Nome igual'
        NOME_ADMISSAO = 'NOME_ADMISSAO', 'Nome igual (desempate pela admissão)'
        SEMELHANCA = 'SEMELHANCA', 'Mesma admissão e nome parecido'
        MANUAL = 'MANUAL', 'Vinculado à mão'

    class Pendencia(models.TextChoices):
        SEM_CORRESPONDENCIA = 'SEM_CORRESPONDENCIA', 'Nenhum usuário com este nome'
        AMBIGUO = 'AMBIGUO', 'Mais de um usuário possível'
        USUARIO_REPETIDO = 'USUARIO_REPETIDO', 'O usuário já está ligado a outra linha'

    importacao = models.ForeignKey(ImportacaoFeriasPlanilha, on_delete=models.CASCADE, related_name='linhas')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='ferias_planilha', verbose_name='Usuário do portal')
    vinculo_origem = models.CharField(max_length=20, choices=Origem.choices, blank=True,
                                      verbose_name='Como foi ligado')
    pendencia = models.CharField(max_length=20, choices=Pendencia.choices, blank=True,
                                 verbose_name='Por que está a vincular')

    linha = models.PositiveIntegerField(default=0, verbose_name='Linha na planilha')
    grupo = models.PositiveSmallIntegerField(default=1, verbose_name='Bloco da planilha',
                                             help_text='Cada "Total de empregados:" fecha um bloco (empresa/filial).')
    codigo = models.CharField(max_length=20, blank=True, verbose_name='Código no Domínio')
    nome = models.CharField(max_length=200, verbose_name='Nome na planilha')
    nome_chave = models.CharField(max_length=200, db_index=True, verbose_name='Nome normalizado')
    admissao = models.DateField(null=True, blank=True, verbose_name='Data de admissão')
    vencimento_ferias = models.DateField(null=True, blank=True, verbose_name='Venc. férias')
    ferias_vencidas = models.BooleanField(default=False, verbose_name='Fér. venc.',
                                          help_text='1 na planilha: tem período aquisitivo completo a gozar.')
    avos_proporcionais = models.CharField(max_length=10, blank=True, verbose_name='Fér. pro. (avos)')

    class Meta:
        verbose_name = 'Pessoa da Programação de Férias'
        verbose_name_plural = 'Pessoas da Programação de Férias'
        ordering = ['nome', 'id']

    def __str__(self):
        return self.nome

    @property
    def a_vincular(self):
        return self.usuario_id is None and self.vinculo_origem != self.Origem.MANUAL


class FeriasPlanilhaPeriodo(models.Model):
    """Um período aquisitivo de uma pessoa, como o DP calculou."""
    pessoa = models.ForeignKey(FeriasPlanilhaPessoa, on_delete=models.CASCADE, related_name='periodos')
    ordem = models.PositiveSmallIntegerField(default=1)
    inicio_aquisitivo = models.DateField(null=True, blank=True, verbose_name='Início aquisitivo')
    fim_aquisitivo = models.DateField(null=True, blank=True, verbose_name='Fim aquisitivo')
    dias_direito = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                       verbose_name='Dias de direito',
                                       help_text='No período em andamento são os dias já adquiridos (avos).')
    dias_gozados = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                       verbose_name='Dias gozados')
    dias_restantes = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                         verbose_name='Dias restantes')
    limite_gozo = models.DateField(null=True, blank=True, verbose_name='Limite p/ gozo',
                                   help_text='Último dia para começar o gozo dentro do período concessivo.')
    gozo_inicio = models.DateField(null=True, blank=True, verbose_name='Início do gozo programado')
    gozo_dias = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Dias do gozo programado')
    abono = models.CharField(max_length=20, blank=True, verbose_name='Abono')
    decimo_terceiro = models.CharField(max_length=20, blank=True, verbose_name='13º')
    dias_faltas = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Dias de faltas')
    dias_afastamento = models.PositiveIntegerField(null=True, blank=True, verbose_name='Dias de afastamento')

    class Meta:
        verbose_name = 'Período da Programação de Férias'
        verbose_name_plural = 'Períodos da Programação de Férias'
        ordering = ['pessoa', 'ordem']

    def __str__(self):
        ini = f'{self.inicio_aquisitivo:%d/%m/%Y}' if self.inicio_aquisitivo else '?'
        fim = f'{self.fim_aquisitivo:%d/%m/%Y}' if self.fim_aquisitivo else '?'
        return f'{self.pessoa}: {ini}–{fim}'

    @property
    def gozo_fim(self):
        if self.gozo_inicio and self.gozo_dias:
            return self.gozo_inicio + timedelta(days=self.gozo_dias - 1)
        return None


class FeriasPlanilhaVinculo(models.Model):
    """Vínculo escolhido à mão, que vale para as próximas importações.

    Chave: nome normalizado + admissão (o código do Domínio se repete entre as empresas da planilha).
    ``usuario`` vazio = "não é ninguém do portal" (não tenta casar sozinho de novo).
    """
    nome_chave = models.CharField(max_length=200, verbose_name='Nome normalizado')
    admissao = models.DateField(null=True, blank=True, verbose_name='Data de admissão')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                                related_name='+', verbose_name='Usuário do portal')
    definido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='Definido por')
    definido_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Vínculo manual da Programação de Férias'
        verbose_name_plural = 'Vínculos manuais da Programação de Férias'
        constraints = [models.UniqueConstraint(fields=['nome_chave', 'admissao'], name='ferias_planilha_vinculo_unico')]

    def __str__(self):
        return f'{self.nome_chave} ({self.admissao or "sem admissão"}) → {self.usuario or "ninguém"}'
