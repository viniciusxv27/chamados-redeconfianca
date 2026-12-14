"""Sugestões para o campo "Empresa de contratação" do cadastro.

Não há uma tabela de empresas da rede: o campo é texto livre. Para a pessoa não
precisar digitar a razão social de cabeça, a tela oferece (datalist) as empresas
que o portal já conhece, nesta ordem:

1. as já digitadas em outros cadastros (as mais usadas primeiro);
2. os emitentes de NF-e do financeiro;
3. a razão social de um CNPJ Filial usado em 2 ou mais cadastros, quando ele aparece
   no cadastro de fornecedores do PIS/Cofins (ex.: 39.410.478/0001-25 → MASTERCEL);
4. o nome da nossa empresa nas notas emitidas (nosso_nome).

Também devolve um mapa raiz do CNPJ (8 dígitos) → empresa, que a tela usa para
preencher a empresa sozinha quando o CNPJ Filial é escolhido e ela está vazia.
Cada fonte de outro app falha em silêncio: sem ela, só some a sugestão.
"""
import re
import unicodedata
from collections import Counter

LIMITE = 40


def _chave(nome):
    sem_acento = unicodedata.normalize('NFKD', nome or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', ' ', sem_acento.casefold()).strip()


def _limpo(nome):
    """Tira espaço sobrando e o sufixo entre parênteses que vem em algumas notas."""
    nome = re.sub(r'\s+', ' ', (nome or '')).strip()
    return re.sub(r'\s*\([^)]*\)\s*$', '', nome).strip()


def _digitos(valor):
    return ''.join(c for c in (valor or '') if c.isdigit())


def _empresas_e_raizes():
    from .models import User
    nomes = {}          # chave → nome mostrado (o primeiro visto ganha)
    raizes = {}         # raiz do CNPJ → nome

    def junta(nome, cnpj=''):
        nome = _limpo(nome)
        chave = _chave(nome)
        if not chave:
            return
        nomes.setdefault(chave, nome)
        raiz = _digitos(cnpj)[:8]
        if len(raiz) == 8:
            raizes.setdefault(raiz, nomes[chave])

    # 1. Já digitadas nos cadastros (e o CNPJ Filial que veio junto).
    contagem = Counter()
    raiz_por_nome = {}
    for nome, cnpj in User.objects.exclude(empresa_contratacao='').values_list('empresa_contratacao', 'branch_cnpj'):
        contagem[nome] += 1
        if cnpj and nome not in raiz_por_nome:
            raiz_por_nome[nome] = cnpj
    for nome, _ in contagem.most_common():
        junta(nome, raiz_por_nome.get(nome, ''))

    # Só CNPJ de filial usado em 2 ou mais cadastros: o de um cadastro só costuma ser a
    # empresa (MEI) do próprio prestador PJ, com o nome da pessoa na razão social.
    uso = Counter(_digitos(c) for c in User.objects.exclude(branch_cnpj='').values_list('branch_cnpj', flat=True))
    cnpjs_filial = {c for c, n in uso.items() if len(c) == 14 and n >= 2}

    # 2. Emitentes de NF-e (financeiro).
    try:
        from financeiro.models_nfe import EmitenteNFe
        for razao, cnpj in EmitenteNFe.objects.values_list('razao_social', 'cnpj'):
            junta(razao, cnpj)
    except Exception:  # noqa: BLE001
        pass

    # 3. CNPJ Filial que está no cadastro de fornecedores do PIS/Cofins.
    if cnpjs_filial:
        try:
            from contagem_caixa.models import FornecedorPisCofins
            for razao, cnpj in FornecedorPisCofins.objects.filter(cnpj__in=cnpjs_filial).values_list('razao_social', 'cnpj'):
                junta(razao, cnpj)
        except Exception:  # noqa: BLE001
            pass

    # 4. Nosso nome nas notas emitidas: a grafia mais usada de cada raiz.
    try:
        from django.db.models import Count
        from financeiro.models_nfe import NotaFiscalEmitida
        linhas = (NotaFiscalEmitida.objects.exclude(nosso_nome='')
                  .values_list('nosso_cnpj', 'nosso_nome').annotate(n=Count('id')).order_by('-n'))
        vistos = set()
        for cnpj, nome, _ in linhas[:200]:
            raiz = _digitos(cnpj)[:8]
            if raiz in vistos:
                continue
            vistos.add(raiz)
            junta(nome, cnpj)
    except Exception:  # noqa: BLE001
        pass

    return list(nomes.values())[:LIMITE], raizes


def contexto_empresas_contratacao():
    """O que as telas de cadastro precisam: a lista para o datalist e o mapa raiz → empresa."""
    try:
        empresas, raizes = _empresas_e_raizes()
    except Exception:  # noqa: BLE001
        empresas, raizes = [], {}
    # Empresas "excluídas" pela tela (admissional/categorias.py) deixam de ser sugeridas,
    # a não ser que algum cadastro volte a usá-las.
    try:
        from admissional.categorias import chaves_ocultas
        from .models import User
        ocultas = chaves_ocultas('EMPRESA')
        if ocultas:
            em_uso = {_chave(n) for n in User.objects.exclude(empresa_contratacao='')
                      .values_list('empresa_contratacao', flat=True).distinct()}
            ocultas -= em_uso
            empresas = [e for e in empresas if _chave(e) not in ocultas]
            raizes = {r: e for r, e in raizes.items() if _chave(e) not in ocultas}
    except Exception:  # noqa: BLE001
        pass
    return {'empresas_contratacao': empresas, 'empresas_por_raiz_cnpj': raizes}


def empresa_digitada(valor):
    """Texto do POST → texto para gravar (espaços normalizados, no tamanho do campo)."""
    return re.sub(r'\s+', ' ', (valor or '')).strip()[:150]
