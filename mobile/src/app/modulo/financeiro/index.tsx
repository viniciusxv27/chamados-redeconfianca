import { type Href, router } from 'expo-router';
import { useEffect } from 'react';
import { View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { AZUL_FINANCEIRO, CartaoTitulo, COR_PAGAR, COR_RECEBER, LinhaMenu, Secao } from '@/components/modulos/financeiro/pecas';
import { BotaoIcone, Cartao, Texto } from '@/components/ui';
import { usePainelFinanceiro } from '@/hooks/modulos/financeiro';
import type { Resumo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Painel do Financeiro: os números do /financeiro/ e o menu da web (nativo no app ou o portal dentro do app). */
export default function PainelFinanceiro() {
  const { data, isPending, error, refetch, isRefetching } = usePainelFinanceiro();

  // Quem só tem o Fechamento de caixa: a web pula o painel (financeiro/views.py:194); o app também.
  useEffect(() => {
    if (data?.somente === 'fechamento') router.replace('/modulo/financeiro/fechamento' as Href);
  }, [data?.somente]);

  return (
    <TelaModulo
      titulo="Financeiro"
      subtitulo="Contas, baixas, bancos e notas"
      carregando={isPending}
      erro={error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="painel"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal('/financeiro/', 'Financeiro')} />}>
      {data ? (
        <>
          {data.somente === 'piscofins' ? (
            <Cartao style={{ padding: 16, gap: 8 }}>
              <Texto variante="corpoForte">PIS/Cofins</Texto>
              <Texto variante="legenda" tom="suave">
                Sua parte do Financeiro é o PIS/Cofins. Ele abre no portal, dentro do app.
              </Texto>
            </Cartao>
          ) : null}
          {data.pagar ? <BlocoResumo titulo="A pagar" cor={COR_PAGAR} r={data.pagar} tipo="PAGAR" /> : null}
          {data.receber ? <BlocoResumo titulo="A receber" cor={COR_RECEBER} r={data.receber} tipo="RECEBER" /> : null}

          {data.contas ? (
            <Secao titulo="Saldo nas contas">
              <Cartao onPress={() => router.push('/modulo/financeiro/bancos' as Href)} style={{ padding: 16, gap: 10 }}>
                <View className="flex-row items-center justify-between">
                  <Texto variante="legenda" tom="suave">
                    Total ({data.contas.length} conta{data.contas.length === 1 ? '' : 's'})
                  </Texto>
                  <Texto variante="titulo3">{reais(data.saldo_total)}</Texto>
                </View>
                {data.contas.slice(0, 5).map((c) => (
                  <View key={c.id} className="flex-row items-center justify-between">
                    <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                      {c.nome}
                    </Texto>
                    <Texto variante="legenda" style={{ color: c.saldo < 0 ? COR_PAGAR : undefined }}>
                      {reais(c.saldo)}
                    </Texto>
                  </View>
                ))}
              </Cartao>
            </Secao>
          ) : null}

          {data.extrato_pendente || data.cartoes_pendentes ? (
            <View className="flex-row flex-wrap gap-3">
              {data.extrato_pendente ? (
                <Indicador rotulo="Linhas do extrato a conciliar" valor={String(data.extrato_pendente)} icone="git-compare-outline" cor={AZUL_FINANCEIRO} />
              ) : null}
              {data.cartoes_pendentes ? <Indicador rotulo="Vendas no cartão a conferir" valor={String(data.cartoes_pendentes)} icone="card-outline" cor={AZUL_FINANCEIRO} /> : null}
            </View>
          ) : null}

          {data.proximos?.length ? (
            <Secao titulo="Vencem até 7 dias">
              <View className="gap-3">
                {data.proximos.map((t) => (
                  <CartaoTitulo key={t.id} t={t} />
                ))}
              </View>
            </Secao>
          ) : null}

          {data.menu.map((g) => (
            <Secao key={g.titulo ?? 'inicio'} titulo={g.titulo ?? 'Início'}>
              <Cartao style={{ paddingHorizontal: 14, paddingVertical: 2 }}>
                {g.itens
                  .filter((i) => i.chave !== 'painel')
                  .map((i) => (
                    <LinhaMenu key={i.chave} item={i} />
                  ))}
              </Cartao>
            </Secao>
          ))}

          {data.ultimos?.length ? (
            <Secao titulo="Últimos registros" direita={<Texto variante="legenda" tom="marca" onPress={() => router.push('/modulo/financeiro/auditoria' as Href)}>Ver tudo</Texto>}>
              <Cartao style={{ padding: 14, gap: 10 }}>
                {data.ultimos.map((r) => (
                  <View key={r.id} className="gap-0.5">
                    <Texto variante="legenda" numberOfLines={2}>
                      {r.usuario} · {r.descricao}
                    </Texto>
                    <Texto variante="legenda" tom="fraco">
                      {dataHora(r.quando)}
                    </Texto>
                  </View>
                ))}
              </Cartao>
            </Secao>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function BlocoResumo({ titulo, cor, r, tipo }: { titulo: string; cor: string; r: Resumo; tipo: 'PAGAR' | 'RECEBER' }) {
  const ir = (situacao: string) => router.push(`/modulo/financeiro/titulos?tipo=${tipo}&situacao=${situacao}` as Href);
  return (
    <Secao titulo={titulo} direita={<Texto variante="legenda" tom="marca" onPress={() => ir('abertos')}>{`${r.total.n} em aberto`}</Texto>}>
      <View className="flex-row flex-wrap gap-3">
        <Cartao onPress={() => ir('vencidos')} style={{ flexBasis: '47%', flexGrow: 1, padding: 14, gap: 4 }}>
          <Texto variante="rotulo" tom="fraco">
            Vencidos
          </Texto>
          <Texto variante="titulo3" style={{ color: r.vencidos.n ? COR_PAGAR : undefined }} numberOfLines={1} adjustsFontSizeToFit>
            {reais(r.vencidos.valor)}
          </Texto>
          <Texto variante="legenda" tom="fraco">{`${r.vencidos.n} título(s)`}</Texto>
        </Cartao>
        <Cartao onPress={() => ir('hoje')} style={{ flexBasis: '47%', flexGrow: 1, padding: 14, gap: 4 }}>
          <Texto variante="rotulo" tom="fraco">
            Hoje
          </Texto>
          <Texto variante="titulo3" numberOfLines={1} adjustsFontSizeToFit>
            {reais(r.hoje.valor)}
          </Texto>
          <Texto variante="legenda" tom="fraco">{`${r.hoje.n} título(s)`}</Texto>
        </Cartao>
        <Cartao onPress={() => ir('semana')} style={{ flexBasis: '47%', flexGrow: 1, padding: 14, gap: 4 }}>
          <Texto variante="rotulo" tom="fraco">
            Próximos 7 dias
          </Texto>
          <Texto variante="titulo3" numberOfLines={1} adjustsFontSizeToFit>
            {reais(r.semana.valor)}
          </Texto>
          <Texto variante="legenda" tom="fraco">{`${r.semana.n} título(s)`}</Texto>
        </Cartao>
        <Cartao onPress={() => ir('abertos')} style={{ flexBasis: '47%', flexGrow: 1, padding: 14, gap: 4 }}>
          <Texto variante="rotulo" tom="fraco">
            Total em aberto
          </Texto>
          <Texto variante="titulo3" style={{ color: cor }} numberOfLines={1} adjustsFontSizeToFit>
            {reais(r.total.valor)}
          </Texto>
          <Texto variante="legenda" tom="fraco">{`${r.total.n} título(s)`}</Texto>
        </Cartao>
      </View>
    </Secao>
  );
}
