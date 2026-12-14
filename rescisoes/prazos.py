"""Prazos das rescisões — legais e operacionais.

Legais:
- verbas rescisórias: até 10 dias corridos do término do contrato (CLT art. 477 §6º, Lei 13.467/2017),
  qualquer que seja o aviso. Conta-se excluindo o dia do término (art. 132 do Código Civil). Pago
  depois, cabe a multa do §8º (um salário);
- eSocial S-2299: até o 10º dia seguinte ao desligamento;
- aviso prévio proporcional (Lei 12.506/2011): 30 dias + 3 por ano completo de casa, até 90. A
  proporcionalidade é direito do empregado (dispensa sem justa causa e acordo); no pedido de demissão
  o aviso do empregado é de 30 dias. A projeção do aviso conta a partir do dia seguinte (Súmula 380 TST).

Prazo legal que cai em fim de semana ou feriado nacional é antecipado para o dia útil anterior
(opção da configuração, ligada por padrão — é o lado seguro). Feriado municipal não entra na conta.

Operacionais (``ConfigRescisoes``):
- DP envia para aprovação em até N dias depois do desligamento;
- Contas a Pagar precisa receber a rescisão aprovada Y dias antes do prazo de pagamento (é o prazo
  dos gestores);
- "vencendo" quando faltam até ``dias_alerta`` dias; "vencido" quando passou.
"""
from dataclasses import dataclass
from datetime import date, timedelta

from quadro_hc.dias_uteis import feriados

DIAS_PAGAMENTO = 10
DIAS_ESOCIAL = 10
AVISO_BASE = 30
AVISO_POR_ANO = 3
AVISO_MAXIMO = 90


def anos_completos(inicio, fim):
    if not inicio or not fim or fim < inicio:
        return 0
    anos = fim.year - inicio.year
    if (fim.month, fim.day) < (inicio.month, inicio.day):
        anos -= 1
    return max(anos, 0)


def dia_util_anterior(dia):
    livres = feriados(dia.year) | feriados(dia.year - 1)
    while dia.weekday() >= 5 or dia in livres:
        dia -= timedelta(days=1)
    return dia


def _legal(base, dias, antecipar):
    alvo = base + timedelta(days=dias)
    return dia_util_anterior(alvo) if antecipar else alvo


def dias_aviso(motivo, tipo_aviso, admissao, referencia):
    """Dias de aviso prévio devidos (0 quando não há aviso)."""
    from .models import Rescisao as R
    if tipo_aviso == R.NAO_SE_APLICA or motivo in (R.JUSTA_CAUSA, R.FIM_EXPERIENCIA, R.FALECIMENTO,
                                                    R.ANTECIPA_EXP_EMPREGADOR, R.ANTECIPA_EXP_EMPREGADO):
        return 0
    if motivo == R.PEDIDO_DEMISSAO:
        return 0 if tipo_aviso == R.DISPENSADO else AVISO_BASE
    return min(AVISO_BASE + AVISO_POR_ANO * anos_completos(admissao, referencia), AVISO_MAXIMO)


def situacao(prazo, hoje, dias_alerta):
    """('vencido'|'vencendo'|'ok', dias restantes)."""
    if prazo is None:
        return 'ok', None
    falta = (prazo - hoje).days
    if falta < 0:
        return 'vencido', falta
    if falta <= dias_alerta:
        return 'vencendo', falta
    return 'ok', falta


@dataclass
class Prazo:
    chave: str
    rotulo: str
    data: date
    cumprido: bool
    situacao: str
    falta: int | None
    base_legal: str = ''

    @property
    def texto_falta(self):
        if self.cumprido:
            return 'cumprido'
        if self.falta is None:
            return ''
        if self.falta < 0:
            return f'vencido há {-self.falta} dia{"s" if self.falta != -1 else ""}'
        if self.falta == 0:
            return 'vence hoje'
        return f'faltam {self.falta} dia{"s" if self.falta != 1 else ""}'


def calcular(r, cfg, hoje=None):
    """Todos os prazos da rescisão e o prazo da etapa em que ela está."""
    from .models import Rescisao as R, TipoDocumento as T
    hoje = hoje or date.today()
    fim = r.data_desligamento
    antecipar = cfg.antecipar_dia_util
    pagamento = _legal(fim, DIAS_PAGAMENTO, antecipar)
    esocial = _legal(fim, DIAS_ESOCIAL, antecipar)
    envio_dp = fim + timedelta(days=cfg.dias_envio_dp)
    chegada_cp = pagamento - timedelta(days=cfg.antecedencia_contas_pagar)

    tipos = {d.tipo for d in r.documentos.all() if not d.removido} if r.pk else set()
    enviado = r.status not in (R.RASCUNHO, R.DEVOLVIDA)
    aprovado = r.status in (R.PAGAMENTO, R.FINALIZACAO, R.ENCERRADA)
    encerrado = r.status in (R.ENCERRADA, R.CANCELADA)

    def p(chave, rotulo, data, cumprido, base=''):
        sit, falta = ('ok', None) if cumprido or encerrado else situacao(data, hoje, cfg.dias_alerta)
        return Prazo(chave, rotulo, data, cumprido, sit, falta, base)

    lista = [
        p('envio', 'DP envia para aprovação', envio_dp, enviado,
          'Prazo interno'),
        p('aprovacao', 'Aprovação chega ao Contas a Pagar', chegada_cp, aprovado, 'Prazo interno'),
        p('pagamento', 'Pagamento das verbas rescisórias', pagamento, bool(r.pago_em), 'CLT art. 477 §6º'),
        p('esocial', 'Envio ao eSocial (S-2299)', esocial, T.ESOCIAL in tipos, 'eSocial S-2299'),
    ]
    por_chave = {x.chave: x for x in lista}
    etapa = {R.RASCUNHO: 'envio', R.DEVOLVIDA: 'envio', R.APROVACAO: 'aprovacao', R.PAGAMENTO: 'pagamento',
             R.FINALIZACAO: 'esocial'}.get(r.status)
    da_etapa = por_chave.get(etapa) if etapa else None
    if da_etapa is not None and da_etapa.cumprido:
        da_etapa = None

    dias = dias_aviso(r.motivo, r.tipo_aviso, r.admissao, r.data_aviso or fim)
    projecao = None
    if dias:
        base = r.data_aviso if (r.tipo_aviso == R.TRABALHADO and r.data_aviso) else fim
        projecao = base + timedelta(days=dias)

    multa = bool(r.pago_em and r.pago_em > pagamento)
    # Pior situação entre os prazos legais ainda em aberto e o da etapa — é a cor do cartão.
    abertos = [x for x in lista if not x.cumprido and (x.chave in ('pagamento', 'esocial') or x is da_etapa)]
    ordem = {'vencido': 0, 'vencendo': 1, 'ok': 2}
    pior = min((x.situacao for x in abertos), key=ordem.get, default='ok') if not encerrado else 'ok'
    return {
        'lista': lista, 'por_chave': por_chave, 'etapa': da_etapa, 'pior': pior,
        'pagamento': pagamento, 'esocial': esocial, 'dias_aviso': dias, 'projecao_aviso': projecao,
        'anos_casa': anos_completos(r.admissao, r.data_aviso or fim), 'multa_477': multa,
    }
