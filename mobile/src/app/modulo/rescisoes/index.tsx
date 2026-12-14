import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { Aviso, dataBR, Folha, Secao, SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { CartaoDaRescisao, ROSA_RESCISAO } from '@/components/modulos/rescisoes/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Segmentado, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { usePainelRescisoes } from '@/hooks/modulos/rescisoes';
import { reais } from '@/utils/dinheiro';

/** Rescisões (/rescisoes/): resumo, fila do Acess, etapas ou histórico, com os filtros da web. */
export default function PainelRescisoes() {
  const rota = useLocalSearchParams<{ modo?: string; situacao?: string; status?: string }>();
  const [modo, setModo] = useState<'kanban' | 'lista'>(rota.modo === 'lista' ? 'lista' : 'kanban');
  const [situacao, setSituacao] = useState(rota.situacao ?? '');
  const [status, setStatus] = useState(rota.status ?? '');
  const [filial, setFilial] = useState<number | null>(null);
  const [etapa, setEtapa] = useState('');
  const [filtros, setFiltros] = useState(false);
  const [texto, setTexto] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setQ(texto.trim()), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const { data, isPending, error, refetch, isRefetching } = usePainelRescisoes({ modo, q, filial, situacao, status: modo === 'lista' ? status : '' });
  const etapas = (data?.etapas ?? []).filter((e) => (etapa ? e.chave === etapa : e.itens.length));
  const filtrando = !!(q || filial || situacao || (modo === 'lista' && status));
  const limpar = () => (setTexto(''), setFilial(null), setSituacao(''), setStatus(''));

  return (
    <TelaModulo
      titulo="Rescisões"
      subtitulo="Departamento Pessoal"
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={data?.acesso.pode_configurar ? <BotaoIcone icone="settings-outline" rotulo="Prazos e acessos" onPress={() => router.push('/modulo/rescisoes/configuracoes' as Href)} /> : undefined}>
      {data ? (
        <>
          {data.acesso.dp ? <Botao titulo="Nova rescisão" icone="add-circle-outline" onPress={() => router.push('/modulo/rescisoes/form' as Href)} /> : null}
          <View className="flex-row gap-3">
            <Indicador rotulo="Abertas" valor={String(data.resumo.abertas)} icone="folder-open-outline" cor={ROSA_RESCISAO} />
            <Indicador rotulo="A pagar" valor={reais(data.resumo.a_pagar)} icone="cash-outline" cor={estado.info} />
          </View>
          <View className="flex-row gap-3">
            <Indicador rotulo="Prazo vencido" valor={String(data.resumo.vencidas)} icone="alert-circle-outline" cor={estado.perigo} />
            <Indicador rotulo={`Vence em ${data.dias_alerta} dia${data.dias_alerta === 1 ? '' : 's'}`} valor={String(data.resumo.vencendo)} icone="time-outline" cor={estado.alerta} />
          </View>
          {data.a_caminho ? (
            <Aviso cor={estado.info} texto={`A caminho: ${data.a_caminho.n} em conferência, somando ${reais(data.a_caminho.total)}. Primeiro prazo de pagamento: ${dataBR(data.a_caminho.proximo)}.`} />
          ) : null}

          {data.desligamentos_acess.length ? (
            <Secao titulo="Desligamentos do Acess sem rescisão">
              {data.desligamentos_acess.map((d) => (
                <Cartao key={d.id} onPress={() => router.push(`/modulo/rescisoes/form?pedido=${d.id}` as Href)} style={{ padding: 14, gap: 2 }} acessibilidade={`Abrir rescisão de ${d.nome}`}>
                  <Texto variante="corpoForte">{d.nome}</Texto>
                  <Texto variante="legenda" tom="suave">
                    {`${d.loja ?? 'Sem loja'} · saída ${dataBR(d.saida) || 'sem data'} · toque para abrir a rescisão`}
                  </Texto>
                </Cartao>
              ))}
            </Secao>
          ) : null}

          <Segmentado
            opcoes={[
              { valor: 'kanban', rotulo: 'Etapas' },
              { valor: 'lista', rotulo: 'Histórico' },
            ]}
            valor={modo}
            aoMudar={setModo}
          />
          <Campo icone="search" placeholder="Nome ou CPF" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
          <View className="flex-row flex-wrap gap-2">
            <Chip rotulo="Vencidos" ativo={situacao === 'vencido'} onPress={() => setSituacao(situacao === 'vencido' ? '' : 'vencido')} />
            <Chip rotulo="Vencendo" ativo={situacao === 'vencendo'} onPress={() => setSituacao(situacao === 'vencendo' ? '' : 'vencendo')} />
            <Chip rotulo={data.filiais.find((f) => f.id === filial)?.nome ?? 'Mais filtros'} ativo={!!filial || (modo === 'lista' && !!status)} onPress={() => setFiltros(true)} />
            {filtrando ? <Chip rotulo="Limpar" ativo={false} onPress={limpar} /> : null}
          </View>

          {data.modo === 'kanban' ? (
            <>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                <Chip rotulo="Todas as etapas" ativo={!etapa} onPress={() => setEtapa('')} />
                {data.etapas.map((e) => (
                  <Chip key={e.chave} rotulo={`${e.rotulo} (${e.itens.length})`} ativo={etapa === e.chave} onPress={() => setEtapa(e.chave)} />
                ))}
              </ScrollView>
              {etapas.map((e) => (
                <Secao key={e.chave} titulo={`${e.rotulo} (${e.itens.length})`}>
                  {e.itens.map((r) => (
                    <CartaoDaRescisao key={r.id} r={r} />
                  ))}
                </Secao>
              ))}
              {etapas.some((e) => e.itens.length) ? null : <Vazio filtrando={filtrando} />}
            </>
          ) : data.rescisoes.length ? (
            data.rescisoes.map((r) => <CartaoDaRescisao key={r.id} r={r} />)
          ) : (
            <Vazio filtrando={filtrando} />
          )}

          <Folha aberta={filtros} titulo="Filtros" aoFechar={() => setFiltros(false)}>
            <Seletor rotulo="Filial" placeholder="Todas" itens={[{ id: 0, nome: 'Todas' }, ...data.filiais]} valor={filial ?? 0} aoEscolher={(id) => setFilial(id || null)} />
            {modo === 'lista' ? <SeletorOpcao rotulo="Etapa" placeholder="Todas" opcoes={[{ valor: '', rotulo: 'Todas' }, ...data.status]} valor={status} aoEscolher={setStatus} /> : null}
            <Botao titulo="Ver resultado" onPress={() => setFiltros(false)} />
          </Folha>
        </>
      ) : null}
    </TelaModulo>
  );
}

function Vazio({ filtrando }: { filtrando: boolean }) {
  return <EstadoVazio icone="document-lock-outline" titulo="Nenhuma rescisão" texto={filtrando ? 'Nada com esses filtros.' : 'As rescisões que você pode ver aparecem aqui.'} />;
}
