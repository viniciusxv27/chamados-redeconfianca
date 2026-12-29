"""Formatação de dinheiro do módulo de Vendas, no padrão brasileiro."""
from decimal import Decimal, InvalidOperation

from django import template
from django.template.base import render_value_in_context
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe

register = template.Library()


def _decimal(valor):
    if valor is None or valor == '':
        return None
    if isinstance(valor, Decimal):
        return valor
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _br(valor, casas=2):
    texto = f'{valor:,.{casas}f}'
    return texto.replace(',', '_').replace('.', ',').replace('_', '.')


@register.filter
def brl(valor):
    """'R$ 1.234,56'. Vazio e zero viram 'R$ 0,00' — em venda, zero é número."""
    numero = _decimal(valor)
    return f'R$ {_br(numero if numero is not None else Decimal("0"))}'


@register.filter
def brl_curto(valor):
    """Versão compacta para legenda: 'R$ 12,3 mil'."""
    numero = _decimal(valor) or Decimal('0')
    if abs(numero) >= 1000:
        return f'R$ {_br(numero / 1000, 1)} mil'
    return f'R$ {_br(numero)}'


SIGLAS = {'ES', 'RJ', 'SP', 'MG', 'PDV', 'II', 'III', 'IV'}


@register.filter
def nome_proprio(nome):
    """'MARIA CLARA DE SOUZA' → 'Maria Clara de Souza' (só na tela; quem não está todo em maiúsculas fica igual)."""
    nome = str(nome or '').strip()
    if nome != nome.upper():
        return nome
    return ' '.join(p if p in SIGLAS else p.lower() if i and p in ('DA', 'DE', 'DO', 'DAS', 'DOS', 'E') else p.capitalize()
                    for i, p in enumerate(nome.split()))


@register.filter
def last_dia(serie):
    """Data do último ponto da série — o template não indexa lista pelo fim."""
    if not serie:
        return ''
    return serie[-1]['dia'].strftime('%d/%m')


@register.filter
def get_item(dicionario, chave):
    """Item de dicionário pela chave (o template não indexa dict por variável)."""
    try:
        return dicionario.get(chave)
    except AttributeError:
        return None


@register.filter
def brl_ou_traco(valor):
    """Como brl, mas vazio vira "—" (célula sem preço na tabela não é R$ 0,00)."""
    numero = _decimal(valor)
    return '—' if numero is None else f'R$ {_br(numero)}'


@register.simple_tag
def aviso_precos_do_popup(popup, user):
    """Os cartões do popup de "tabela atualizada", ou None se o popup é de outro assunto.

    Só roda quando há popup na tela. Qualquer falha cai no texto simples do popup: ele
    aparece em toda a navegação, então um erro aqui não pode derrubar a página.
    """
    from django.db import transaction

    from ..models import ImportacaoPrecos
    from ..permissions import pode

    try:
        with transaction.atomic():
            aviso = ImportacaoPrecos.objects.filter(popup_id=popup.pk).values_list('aviso', flat=True).first()
            if not aviso:
                return None
            return {**aviso, 'pode_ver_tabela': pode(user, 'modulo.ver')}
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Linhas das tabelas do Painel Diário e das Parciais (vendas/painel/_blocos.html)
# ---------------------------------------------------------------------------
# 23/12/2026: o detalhado por CN da rede tem mais de 7 mil células, e o template perguntava por uns 12 campos em cada
# uma (1 s só de desenho). Aqui sai o mesmo HTML, letra por letra (teste_vendas_desempenho.py compara os dois).
def _celula(c, html, primeira=False, linha=None, aberta=False):
    v = c.get('v', '')
    texto = html(v)
    classes = html(c.get('cls', ''))
    if c.get('al'):
        classes += f" {html(c['al'])}"
    if isinstance(v, str) and v[:2] == 'R$':
        classes += ' rs'
    dica = f' title="{html(c["tit"])}"' if c.get('tit') else ''
    linha = linha or {}
    if primeira and linha.get('abre'):
        miolo = (f'<button type="button" class="pn-abre" data-abre="{html(linha["abre"])}" aria-expanded="{"true" if aberta else "false"}" '
                 f'title="{html(linha.get("abre_tit", "Ver os CNs desta loja"))}">{texto}</button>')
    elif primeira and linha.get('href'):
        miolo = f'<a href="{html(linha["href"])}">{texto}</a>'
    elif linha and c.get('img'):
        miolo = (f'<img class="pn-situacao" src="{html(c["img"])}" alt="" aria-hidden="true">'
                 f'<small class="pn-situacao-txt">{texto}</small>')
    elif linha and c.get('gente'):   # BSC (29/12/2026): foto, nome e a loja embaixo, numa célula só
        g = c['gente']
        foto = f'<img src="{html(g["foto"])}" alt="" loading="lazy">' if g['foto'] else html(g['ini'])
        estrela = ' <i class="fas fa-star pn-estrela" aria-label="vendeu todos os microindicadores"></i>' if c.get('estrela') else ''
        miolo = (f'<span class="bsc-foto" aria-hidden="true">{foto}</span><span class="bsc-quem"><b>{html(nome_proprio(g["nome"]))}{estrela}</b>'
                 f'<small>{html(nome_proprio(g["sub"]))}</small></span>')
    elif linha and c.get('lugar'):
        miolo = f'<span class="bsc-lugar">{texto}</span>'
    elif linha and 'barra' in c:
        miolo = f'<b>{texto}</b><span class="bsc-barra" aria-hidden="true"><i style="width: {c["barra"]}%"></i></span>'
    elif linha and c.get('trofeu'):
        miolo = f'<img class="pn-trofeu-mini" src="{html(c["trofeu"])}" alt="" aria-hidden="true">{texto}'
    elif linha and c.get('estrela'):
        miolo = f'{html(c["estrela"])} <i class="fas fa-star pn-estrela" aria-label="vendeu todos os microindicadores"></i>'
    elif c.get('l1'):
        miolo = f'<span class="pn-l1">{html(c["l1"])}</span><small class="pn-l2">{html(c.get("l2", ""))}</small>'
    elif c.get('ic'):
        miolo = f'<span class="pn-pct"><i class="fas {html(c["ic"])}"></i> {texto}</span>'
    else:
        miolo = texto
    if linha.get('det') and 'nome' in classes.split():
        miolo = (f'<button type="button" class="pn-abre pn-abre-det" data-abre-det="{html(linha["det_id"])}" aria-expanded="false" '
                 f'title="{html(linha.get("det_tit", "Ver a meta e o realizado de cada pilar"))}">{miolo}</button>')
    elif linha.get('contestar') and 'chamado' in c:
        if c['chamado']:
            miolo = f'<a href="/tickets/{c["chamado"]}/" data-pagina="1" target="_blank" rel="noopener">{texto}</a>'
        if not linha['contestar']['chamado']:
            miolo = (miolo if c['chamado'] else '') + '<button type="button" class="pn-contesta-bt">Contestar</button>'
    return f'<td class="{classes}"{dica}>{miolo}</td>'


def _escritor(context):
    """O mesmo que ``{{ valor }}`` faz (escape e número no formato daqui)."""
    return lambda valor: conditional_escape(valor) if type(valor) is str else render_value_in_context(valor, context)


def _detalhe(l, html, colunas, mais):
    """A linha escondida embaixo da linha do BSC: pilar a pilar, com meta, realizado e meta com GAP."""
    det = l['det']
    cab = ''.join(f'<th{"" if i else " class=txt"}>{html(c)}</th>' for i, c in enumerate(det['cols']))
    corpo = ''.join('<tr>' + ''.join(f'<td{"" if i else " class=txt"} data-rot="{html(det["cols"][i])}">{html(v)}</td>' for i, v in enumerate(x)) + '</tr>'
                    for x in det['linhas'])
    nota = f'<p>{html(det["nota"])}</p>' if det.get('nota') else ''
    return (f'<tr class="pn-det-lin{mais}" data-det-de="{html(l["det_id"])}" hidden><td colspan="{colunas}"><div class="pn-det-caixa">'
            f'<table data-rc-wrapped="1"><thead><tr>{cab}</tr></thead><tbody>{corpo}</tbody></table>{nota}</div></td></tr>')


@register.simple_tag(takes_context=True)
def linhas_da_tabela(context, b):
    """As <tr> do corpo de uma tabela do painel."""
    html, arvore, aberta = _escritor(context), b.get('arvore'), b.get('aberta')
    if not b['linhas']:
        return mark_safe(f'<tr><td colspan="{len(b["cols"])}" class="vazio">{html(b.get("vazio", ""))}</td></tr>')
    saida = []
    for n, l in enumerate(b['linhas'], 1):
        pai = f' data-pai="{html(l["pai"])}"{"" if aberta else " hidden"}' if l.get('pai') else ''
        mais, extra = ' pn-mais' if n > 15 and not arvore else '', ''
        det, cont = l.get('det'), l.get('contestar')
        if det or cont:   # 23/12/2026: a linha do BSC abre o detalhe; a da Conferência, a contestação
            extra = ' pn-clica'
        if cont:
            pai += (f' data-contestar="{html(str(cont["venda"]))}" data-item="{html(cont["item"])}"'
                    f' data-chamado="{html(str(cont["chamado"]))}"')
        saida.append(f'<tr class="{html(l.get("cls", ""))}{mais}{extra}"{pai}>')
        saida.extend(_celula(c, html, i == 0, l, aberta) for i, c in enumerate(l['cels']))
        saida.append('</tr>')
        if det:
            saida.append(_detalhe(l, html, len(b['cols']), mais))
    return mark_safe(''.join(saida))


@register.simple_tag(takes_context=True)
def pe_da_tabela(context, b):
    """O <tfoot> com a linha de total."""
    html, total = _escritor(context), b['total']
    return mark_safe(f'<tfoot><tr class="total {html(total.get("cls", ""))}">' + ''.join(_celula(c, html) for c in total['cels'])
                     + '</tr></tfoot>')
