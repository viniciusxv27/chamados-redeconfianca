"""As "categorias" que se criam digitando nas telas de criação e pré-cadastro de usuário:
a Empresa de contratação e o Cargo. Não têm tabela própria — cada uma é o texto gravado
nos cadastros —, então editar o nome é trocar o texto em todos os cadastros que o usam, e
excluir é decidir o que fazer com esses cadastros: mover para outra ou deixar o campo vazio.

Empresa que não está em cadastro nenhum (veio das notas fiscais ou do PIS/Cofins só como
sugestão) é "excluída" deixando de ser sugerida (``OpcaoCadastroOculta``).

Toda troca em cadastro vira linha no histórico do colaborador (UserChangeLog), como a edição.
"""
import re
import unicodedata

from django.db import transaction

CAMPOS = {
    'EMPRESA': {'campo': 'empresa_contratacao', 'rotulo': 'Empresa de contratação', 'tamanho': 150},
    'CARGO': {'campo': 'job_title', 'rotulo': 'Cargo', 'tamanho': 100},
}


class ErroCategoria(Exception):
    pass


def chave(nome):
    sem_acento = unicodedata.normalize('NFKD', nome or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', ' ', sem_acento.casefold()).strip()


def limpo(nome):
    return re.sub(r'\s+', ' ', (nome or '')).strip()


def _config(tipo):
    if tipo not in CAMPOS:
        raise ErroCategoria('Categoria desconhecida.')
    return CAMPOS[tipo]


def chaves_ocultas(tipo):
    from .models import OpcaoCadastroOculta
    try:
        # Savepoint: sem a tabela (migração ainda não rodou), o erro não derruba a transação da tela.
        with transaction.atomic():
            return set(OpcaoCadastroOculta.objects.filter(campo=tipo).values_list('chave', flat=True))
    except Exception:  # noqa: BLE001 — nesse caso nada fica oculto
        return set()


def _usos(tipo):
    """chave → {'nome': grafia mais usada, 'ids': [ids dos cadastros]}."""
    from users.models import User
    campo = _config(tipo)['campo']
    grupos = {}
    for pk, valor in User.objects.exclude(**{campo: ''}).exclude(**{f'{campo}__isnull': True}).values_list('id', campo):
        nome = limpo(valor)
        k = chave(nome)
        if not k:
            continue
        g = grupos.setdefault(k, {'grafias': {}, 'ids': []})
        g['ids'].append(pk)
        g['grafias'][nome] = g['grafias'].get(nome, 0) + 1
    for g in grupos.values():
        g['nome'] = max(g['grafias'].items(), key=lambda kv: (kv[1], kv[0]))[0]
    return grupos


def listar(tipo):
    """[{'chave','nome','usos','so_sugestao'}], em ordem alfabética."""
    _config(tipo)
    grupos = _usos(tipo)
    itens = {k: {'chave': k, 'nome': g['nome'], 'usos': len(g['ids']), 'so_sugestao': False}
             for k, g in grupos.items()}
    if tipo == 'EMPRESA':
        ocultas = chaves_ocultas(tipo)
        try:
            from users.empresas_contratacao import _empresas_e_raizes
            sugestoes, _ = _empresas_e_raizes()
        except Exception:  # noqa: BLE001
            sugestoes = []
        for nome in sugestoes:
            k = chave(nome)
            if k and k not in itens and k not in ocultas:
                itens[k] = {'chave': k, 'nome': limpo(nome), 'usos': 0, 'so_sugestao': True}
    return sorted(itens.values(), key=lambda i: chave(i['nome']))


def _gravar(tipo, ids, novo_valor, autor, ip=None):
    """Troca o campo nos cadastros ``ids`` e registra no histórico de cada um."""
    from users.auditoria import CAMPOS_AUDITADOS
    from users.models import User, UserChangeLog
    cfg = _config(tipo)
    campo = cfg['campo']
    rotulo = dict(CAMPOS_AUDITADOS).get(campo, cfg['rotulo'])
    antes = dict(User.objects.filter(id__in=ids).values_list('id', campo))
    mudam = [pk for pk, v in antes.items() if (v or '') != novo_valor]
    if not mudam:
        return 0
    User.objects.filter(id__in=mudam).update(**{campo: novo_valor})
    UserChangeLog.objects.bulk_create([
        UserChangeLog(target_id=pk, changed_by=autor, field=campo, field_label=rotulo,
                      old_value=antes[pk] or '—', new_value=novo_valor or '—', ip=ip)
        for pk in mudam
    ])
    return len(mudam)


def _ocultar(tipo, k, nome, autor):
    from .models import OpcaoCadastroOculta
    OpcaoCadastroOculta.objects.get_or_create(campo=tipo, chave=k,
                                              defaults={'nome': nome[:160], 'ocultada_por': autor})


def renomear(tipo, k, novo_nome, autor, ip=None):
    """Troca o nome em todos os cadastros. Devolve (nome_gravado, quantos cadastros mudaram)."""
    cfg = _config(tipo)
    novo = limpo(novo_nome)[:cfg['tamanho']]
    if len(chave(novo)) < 2:
        raise ErroCategoria('Digite o novo nome (ao menos 2 letras).')
    grupos = _usos(tipo)
    if k not in grupos:
        raise ErroCategoria('Nenhum cadastro usa este nome: não há o que renomear.')
    ids = list(grupos[k]['ids'])
    destino = grupos.get(chave(novo))
    if destino and chave(novo) != k:
        # Já existe com este nome: renomear é juntar as duas, todas com a grafia digitada.
        ids += destino['ids']
    with transaction.atomic():
        n = _gravar(tipo, ids, novo, autor, ip)
        if tipo == 'EMPRESA' and chave(novo) != k:
            _ocultar(tipo, k, grupos[k]['nome'], autor)
        if tipo == 'EMPRESA':
            from .models import OpcaoCadastroOculta
            OpcaoCadastroOculta.objects.filter(campo=tipo, chave=chave(novo)).delete()
    return novo, n


def excluir(tipo, k, acao, autor, destino='', ip=None):
    """Exclui a categoria. ``acao``: 'mover' (para ``destino``), 'limpar' (campo vazio) ou,
    sem cadastro usando, só deixar de sugerir. Devolve quantos cadastros mudaram."""
    cfg = _config(tipo)
    grupos = _usos(tipo)
    grupo = grupos.get(k)
    nome = grupo['nome'] if grupo else ''
    if not grupo:
        nome = next((i['nome'] for i in listar(tipo) if i['chave'] == k), '')
        if not nome:
            raise ErroCategoria('Esta opção não existe mais. Atualize a lista.')
        if tipo != 'EMPRESA':
            raise ErroCategoria('Nenhum cadastro usa este cargo.')
        _ocultar(tipo, k, nome, autor)
        return 0
    with transaction.atomic():
        if acao == 'mover':
            novo = limpo(destino)[:cfg['tamanho']]
            if len(chave(novo)) < 2:
                raise ErroCategoria('Escolha para onde mover os cadastros.')
            if chave(novo) == k:
                raise ErroCategoria('Escolha outra opção para mover (a mesma não muda nada).')
            existente = grupos.get(chave(novo))
            if existente:
                novo = existente['nome']
            n = _gravar(tipo, grupo['ids'], novo, autor, ip)
        elif acao == 'limpar':
            n = _gravar(tipo, grupo['ids'], '', autor, ip)
        else:
            raise ErroCategoria(f'"{nome}" está em {len(grupo["ids"])} cadastro(s): escolha mover ou limpar.')
        if tipo == 'EMPRESA':
            _ocultar(tipo, k, nome, autor)
    return n
