/**
 * Acompanhamento de Fibras — o Kanban do /acompanhamento-fibras/ no celular: período, loja (só SUPERADMIN),
 * busca, uma coluna de status por vez (com a contagem de cada uma e o "Ver mais") e o cartão de cada venda,
 * que abre a ficha com o "Tratar Fibra". O SUPERADMIN libera/bloqueia o módulo para os gerentes aqui mesmo.
 */
import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { AgendaFibras, BotaoAgenda } from '@/components/modulos/acompanhamento_fibras/agenda';
import { CartaoVenda, COR_ACOMP_FIBRAS, corDoStatus, Faixa } from '@/components/modulos/acompanhamento_fibras/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, Entrada, EstadoVazio, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useKanbanFibras, useLiberarGerentes } from '@/hooks/modulos/acompanhamento_fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { FiltroKanban, Kanban } from '@/services/modulos/acompanhamento_fibras';
import { numero } from '@/utils/dinheiro';
import { comAlfa, dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

export default function KanbanFibras() {
  // ?agenda=hoje (ou AAAA-MM-DD), como o link do botão da web.
  const p = useLocalSearchParams<{ agenda?: string }>();
  const [agenda, setAgenda] = useState(p.agenda ?? '');
  const [periodo, setPeriodo] = useState('60');
  const [loja, setLoja] = useState('');
  const [busca, setBusca] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const [ver, setVer] = useState('');
  const [coluna, setColuna] = useState('');

  const filtro = useMemo<FiltroKanban>(() => ({ periodo, loja, q: buscaAplicada, ver, agenda }), [periodo, loja, buscaAplicada, ver, agenda]);
  const kanban = useKanbanFibras(filtro);
  const d = kanban.data;
  const atual = d?.colunas.find((c) => c.chave === coluna) ?? d?.colunas.find((c) => c.total > 0) ?? d?.colunas[0];

  function mudarFiltro(f: () => void) {
    f();
    setVer('');
  }

  return (
    <TelaModulo
      titulo="Acompanhamento de Fibras"
      subtitulo={d ? (d.superadmin ? 'Todas as lojas · só para acompanhar' : `As fibras da ${d.minha_loja || 'sua loja'}`) : 'Kanban das vendas de fibra'}
      esqueleto="lista"
      carregando={kanban.isPending}
      erro={kanban.isError && !d ? kanban.error : undefined}
      aoAtualizar={() => void kanban.refetch()}
      atualizando={kanban.isRefetching}
      direita={
        <View className="flex-row items-center gap-1">
          {d?.excel ? (
            <BotaoIcone icone="download-outline" rotulo={`Exportar em Excel ${numero(d.total_exportar ?? 0)} venda(s), com os filtros da tela`} onPress={() => void abrirArquivo(d.excel!, 'acompanhamento-fibras.xlsx')} />
          ) : null}
          <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => abrirNoPortal(d?.url_web ?? '/acompanhamento-fibras/', 'Acompanhamento de Fibras')} />
        </View>
      }>
      {d ? (
        <>
          {d.superadmin && d.liberacao ? <CartaoLiberacao kanban={d} /> : null}

          {!d.agenda ? <BotaoAgenda total={d.agendadas_hoje ?? 0} aoTocar={() => setAgenda('hoje')} /> : null}

          {!d.agenda ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginHorizontal: -20 }} contentContainerStyle={{ paddingHorizontal: 20, gap: 8 }}>
              {d.periodos.map((p) => (
                <Chip key={p.valor} rotulo={p.rotulo} ativo={periodo === p.valor} onPress={() => mudarFiltro(() => setPeriodo(p.valor))} />
              ))}
            </ScrollView>
          ) : null}
          {d.lojas.length ? (
            <Seletor
              rotulo="Loja"
              placeholder="Todas as lojas"
              itens={[{ id: 0, nome: 'Todas as lojas' }, ...d.lojas.map((l, i) => ({ id: i + 1, nome: l }))]}
              valor={loja ? d.lojas.indexOf(loja) + 1 : 0}
              aoEscolher={(id) => mudarFiltro(() => setLoja(id ? (d.lojas[id - 1] ?? '') : ''))}
            />
          ) : null}
          <Campo
            icone="search-outline"
            placeholder="Cliente, venda, protocolo, CPF, vendedor…"
            value={busca}
            onChangeText={setBusca}
            returnKeyType="search"
            autoCorrect={false}
            onSubmitEditing={() => mudarFiltro(() => setBuscaAplicada(busca.trim()))}
            onBlur={() => mudarFiltro(() => setBuscaAplicada(busca.trim()))}
          />
          {d.agenda ? <AgendaFibras agenda={d.agenda} aoMudarDia={setAgenda} aoVoltar={() => setAgenda('')} /> : null}
          {d.agenda ? null : (
            <Texto variante="legenda" tom="fraco">
              {`${numero(d.total)} venda${d.total === 1 ? '' : 's'} no período`}
            </Texto>
          )}

          {d.agenda ? null : !d.superadmin && !d.total && !d.busca ? (
            <EstadoVazio icone="file-tray-outline" titulo="Nenhuma fibra da sua loja" texto="Nada neste período. Troque o período para ver mais." />
          ) : (
            <>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginHorizontal: -20 }} contentContainerStyle={{ paddingHorizontal: 20, gap: 8 }}>
                {d.colunas.map((c) => (
                  <ColunaChip key={c.chave} rotulo={c.rotulo} total={c.total} cor={corDoStatus(c.chave)} ativo={atual?.chave === c.chave} aoTocar={() => setColuna(c.chave)} />
                ))}
              </ScrollView>
              {atual ? (
                atual.itens.length ? (
                  <View className="gap-3">
                    {atual.itens.map((f, i) => (
                      <Entrada key={f.id} indice={i < 6 ? i : 0}>
                        <CartaoVenda f={f} mostrarLoja={d.lojas.length > 0} />
                      </Entrada>
                    ))}
                    {atual.faltam ? (
                      <Botao titulo={`Ver mais ${numero(atual.faltam)}`} variante="secundario" icone="chevron-down" carregando={kanban.isFetching && ver === atual.chave} onPress={() => setVer(atual.chave)} />
                    ) : null}
                  </View>
                ) : (
                  <EstadoVazio icone="file-tray-outline" titulo="Nenhuma venda" texto={`Nada em “${atual.rotulo}” com esse filtro.`} />
                )
              ) : null}
            </>
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}

function ColunaChip({ rotulo, total, cor, ativo, aoTocar }: { rotulo: string; total: number; cor: string; ativo: boolean; aoTocar: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={aoTocar}
      vibrar
      accessibilityState={{ selected: ativo }}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: 8,
        height: 36,
        paddingHorizontal: 12,
        borderRadius: 999,
        borderWidth: 1,
        borderColor: ativo ? cor : cores.borda,
        backgroundColor: ativo ? comAlfa(cor, 0.14) : cores.superficie,
      }}>
      <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: cor }} />
      <Texto variante="legenda" style={{ color: ativo ? cor : cores.texto }}>
        {rotulo}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {String(total)}
      </Texto>
    </Pressionavel>
  );
}

/** A faixa da liberação para os gerentes (só SUPERADMIN), com o botão de liberar/bloquear. */
function CartaoLiberacao({ kanban }: { kanban: Kanban }) {
  const lib = kanban.liberacao!;
  const liberar = useLiberarGerentes();
  const g = lib.gerentes;

  function confirmar() {
    const vaiLiberar = !lib.liberado;
    Alert.alert(
      vaiLiberar ? 'Liberar para os gerentes?' : 'Bloquear para os gerentes?',
      vaiLiberar
        ? 'Cada gerente (usuário Padrão com "Gerente" no cargo) passa a ver as fibras da loja dele, só para ver e abrir suporte.'
        : 'Só o SUPERADMIN volta a ver o Acompanhamento de Fibras.',
      [
        { text: 'Cancelar', style: 'cancel' },
        {
          text: vaiLiberar ? 'Liberar' : 'Bloquear',
          style: vaiLiberar ? 'default' : 'destructive',
          onPress: () =>
            liberar.mutate(vaiLiberar, {
              onSuccess: (r) => Alert.alert('Pronto', r.mensagem),
              onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
            }),
        },
      ],
    );
  }

  return (
    <Cartao style={{ padding: 14, gap: 10, borderLeftWidth: 3, borderLeftColor: lib.liberado ? estado.sucesso : COR_ACOMP_FIBRAS }}>
      <Texto variante="corpo" style={{ fontWeight: '600' }}>
        {lib.liberado ? 'Liberado para os gerentes' : 'Só o SUPERADMIN vê este módulo'}
      </Texto>
      <Texto variante="legenda" tom="suave">
        {lib.liberado
          ? `Cada gerente vê as fibras da loja dele, só para ver e abrir suporte.${lib.por ? ` Liberado por ${lib.por}${lib.em ? ` em ${dataHora(lib.em)}` : ''}.` : ''}`
          : 'Ao liberar, cada gerente (usuário Padrão com "Gerente" no cargo) passa a ver as fibras da loja dele, só para ver e abrir suporte.'}
      </Texto>
      <Faixa
        cor={g.sem_loja ? estado.alerta : estado.info}
        icone="people-outline"
        texto={`${g.total} gerente${g.total === 1 ? '' : 's'} hoje · ${g.com_loja} com a loja achada em Fibras${g.sem_loja ? ` · ${g.sem_loja} sem loja de Fibras (não verão vendas)` : ''}.`}
      />
      <Botao
        titulo={lib.liberado ? 'Bloquear para os gerentes' : 'Liberar para os gerentes'}
        icone={lib.liberado ? 'lock-closed-outline' : 'lock-open-outline'}
        variante={lib.liberado ? 'perigo' : 'primario'}
        carregando={liberar.isPending}
        onPress={confirmar}
      />
    </Cartao>
  );
}
