import { type Href, router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Pressable, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Atalho, Aviso, avisar, CartaoContestacao, COR_CONTESTACAO, confirmar, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Cartao, Chip, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoGestao, useGestao, useSalvarNoCarrinhoGestor } from '@/hooks/modulos/contestacao';
import { contestacaoGestao, type Decisao, type FiltroGestao, type Gestao } from '@/services/modulos/contestacao';
import { useCores } from '@/providers/tema';

const CHAVE_METRICA: Record<string, keyof Gestao['metricas']> = {
  pending: 'pending',
  awaiting_manager: 'awaiting_manager',
  confirmed: 'confirmed',
  rejected: 'rejected',
  denied: 'denied',
  '': 'todas',
};

function mesAtual() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function mudarMes(mes: string, delta: number) {
  const [a, m] = mes.split('-').map(Number);
  const d = new Date(a, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/**
 * Gerenciar contestações (/contestacao/gerenciar/): status, cartões por loja (a lista sai com a
 * loja escolhida, como na web), marcar várias para o carrinho do gestor ou pagar em lote, e
 * reiniciar a loja (encerra as abertas para ela refazer).
 */
export default function GestaoContestacao() {
  const [status, setStatus] = useState('pending');
  const [setor, setSetor] = useState('');
  const [antigas, setAntigas] = useState(false);
  const [mes, setMes] = useState(mesAtual());
  const [marcadas, setMarcadas] = useState<number[]>([]);
  const filtro = useMemo<FiltroGestao>(() => ({ status, setor: setor || undefined, antigas, opened_month: status === '' ? mes : undefined }), [status, setor, antigas, mes]);
  const consulta = useGestao(filtro);
  const g = consulta.data;
  const salvar = useSalvarNoCarrinhoGestor();
  const pagarLote = useAcaoGestao((ids: number[]) => contestacaoGestao.pagarLote(ids));
  const reiniciar = useAcaoGestao((loja: string) => contestacaoGestao.reiniciarLoja(loja));
  const cores = useCores();

  function trocarStatus(s: string) {
    setStatus(s);
    setSetor('');
    setMarcadas([]);
  }

  function marcar(id: number) {
    setMarcadas((m) => (m.includes(id) ? m.filter((x) => x !== id) : [...m, id]));
  }

  async function porNoCarrinho(decisao: Decisao, rotulo: string) {
    const ok = await avisar(salvar.mutateAsync({ ids: marcadas, decisao }), `${marcadas.length} no carrinho do gestor: ${rotulo}.`);
    if (ok) setMarcadas([]);
  }

  async function pedirReinicio(loja: string) {
    const ok = await confirmar(
      'Reiniciar a loja',
      `As contestações em andamento de ${loja} viram "Negada", com histórico, e a loja pode contestar de novo. Continuar?`,
      'Reiniciar',
      true,
    );
    if (ok) void avisar(reiniciar.mutateAsync(loja));
  }

  return (
    <TelaModulo
      titulo="Gerenciar"
      subtitulo="Contestação"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {g ? (
        <>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }} style={{ marginHorizontal: -20 }}>
            {g.filtros.map((f) => {
              const m = g.metricas[CHAVE_METRICA[f.valor] ?? 'todas'];
              return <Chip key={f.valor || 'todas'} rotulo={`${f.rotulo} · ${m?.linhas ?? 0}`} ativo={status === f.valor} onPress={() => trocarStatus(f.valor)} />;
            })}
          </ScrollView>
          <View className="flex-row flex-wrap gap-2">
            <Chip rotulo={antigas ? 'Rodadas anteriores' : `Rodada corrente${g.antigas_conta ? ` (${g.antigas_conta} antigas)` : ''}`} ativo={antigas} onPress={() => setAntigas((v) => !v)} />
          </View>
          {status === '' ? (
            <View className="flex-row items-center gap-3">
              <Botao titulo="‹" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setMes((m) => mudarMes(m, -1))} />
              <Texto variante="corpoForte">Abertas em {mes.split('-').reverse().join('/')}</Texto>
              <Botao titulo="›" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setMes((m) => mudarMes(m, 1))} />
            </View>
          ) : null}

          <View className="gap-3">
            <Atalho icone="cart-outline" titulo="Carrinho do gestor" texto="Decisões marcadas, aplicar todas de uma vez" rota="/modulo/contestacao/gestao/carrinho" numero={g.carrinho_total} />
          </View>

          {g.com_cartoes ? (
            <Secao titulo="LOJAS">
              {g.cartoes.map((c) => (
                <Cartao key={c.filial} onPress={() => setSetor(setor === c.filial ? '' : c.filial)} style={{ padding: 14, gap: 6, borderWidth: setor === c.filial ? 2 : 0, borderColor: COR_CONTESTACAO }}>
                  <View className="flex-row items-center justify-between gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {c.filial}
                    </Texto>
                    <Selo texto={String(c.total)} cor={COR_CONTESTACAO} ponto={false} />
                  </View>
                  {c.restante ? <Selo texto={c.expirado ? 'Prazo de análise vencido' : `Analisar em ${c.restante}`} cor={c.expirado ? estado.perigo : estado.alerta} /> : null}
                  {status === 'pending' && setor === c.filial ? (
                    <Botao titulo="Reiniciar a loja" icone="refresh-outline" variante="fantasma" tamanho="sm" larguraTotal={false} carregando={reiniciar.isPending} onPress={() => void pedirReinicio(c.filial)} />
                  ) : null}
                </Cartao>
              ))}
              {!g.cartoes.length ? <EstadoVazio icone="checkmark-done-outline" titulo="Nada aqui" texto="Nenhuma contestação com essa situação." /> : null}
              {g.lojas_sem_envio.length && status === 'pending' ? (
                <Aviso texto={`Sem envio na rodada: ${g.lojas_sem_envio.slice(0, 30).join(', ')}${g.lojas_sem_envio.length > 30 ? '…' : ''}`} cor={estado.info} icone="storefront-outline" />
              ) : null}
            </Secao>
          ) : null}

          {g.resultados.length ? (
            <Secao titulo={setor ? `CONTESTAÇÕES · ${setor}` : 'CONTESTAÇÕES'}>
              {status === 'pending' || status === 'confirmed' ? (
                <Texto variante="legenda" tom="suave">
                  Toque no quadrado para marcar várias.
                </Texto>
              ) : null}
              {g.resultados.map((c) => (
                <View key={c.id} className="flex-row items-start gap-2">
                  {status === 'pending' || status === 'confirmed' ? (
                    <Pressable onPress={() => marcar(c.id)} hitSlop={8} accessibilityLabel={`Marcar ${c.id}`} style={{ paddingTop: 18 }}>
                      <Icone nome={marcadas.includes(c.id) ? 'checkbox' : 'square-outline'} tamanho={22} cor={marcadas.includes(c.id) ? COR_CONTESTACAO : cores.texto3} />
                    </Pressable>
                  ) : null}
                  <View className="flex-1">
                    <CartaoContestacao
                      c={c}
                      onPress={() => router.push(`/modulo/contestacao/contestacao/${c.id}` as Href)}
                      direita={c.no_carrinho ? <Selo texto="No carrinho" cor={COR_CONTESTACAO} ponto={false} /> : null}
                    />
                  </View>
                </View>
              ))}
            </Secao>
          ) : g.com_cartoes && !setor && g.cartoes.length ? (
            <Texto variante="legenda" tom="suave">
              Escolha uma loja para ver as contestações.
            </Texto>
          ) : null}

          {marcadas.length ? (
            <Cartao style={{ padding: 14, gap: 8 }}>
              <Texto variante="corpoForte">{marcadas.length} marcada(s)</Texto>
              {status === 'pending' ? (
                <View className="flex-row flex-wrap gap-2">
                  <Botao titulo="De acordo" tamanho="sm" larguraTotal={false} carregando={salvar.isPending} onPress={() => void porNoCarrinho('approved', 'de acordo')} />
                  <Botao titulo="Aprovar e contestar" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void porNoCarrinho('approved_and_contested', 'aprovar e contestar')} />
                  <Botao titulo="Negar" variante="perigo" tamanho="sm" larguraTotal={false} onPress={() => void porNoCarrinho('rejected', 'negar')} />
                </View>
              ) : (
                <Botao
                  titulo={`Marcar ${marcadas.length} como paga(s)`}
                  icone="cash-outline"
                  carregando={pagarLote.isPending}
                  onPress={async () => {
                    if (await confirmar('Pagar em lote', `Marcar ${marcadas.length} contestação(ões) como paga(s)?`, 'Marcar pagas')) {
                      if (await avisar(pagarLote.mutateAsync(marcadas))) setMarcadas([]);
                    }
                  }}
                />
              )}
              <Botao titulo="Desmarcar" variante="fantasma" tamanho="sm" onPress={() => setMarcadas([])} />
            </Cartao>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
