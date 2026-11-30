import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { compartilharPlanilha, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Botao, Cartao, EstadoVazio, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAssinaturas, usePainelContracheque } from '@/hooks/modulos/contracheque';

type Lista = 'pendentes' | 'sem';

/** Acompanhamento das assinaturas de um mês (as contas do relatório de assinaturas da web) e o relatório CSV. */
export default function AssinaturasContracheque() {
  const painel = usePainelContracheque();
  const [mes, setMes] = useState<number | undefined>(undefined);
  const [ano, setAno] = useState<number | undefined>(undefined);
  const consulta = useAssinaturas(mes, ano);
  const a = consulta.data;
  const [lista, setLista] = useState<Lista>('pendentes');
  const [baixando, setBaixando] = useState(false);

  async function relatorio() {
    setBaixando(true);
    try {
      const { data } = await consulta.refetch(); // o link vale 5 min
      if (data?.relatorio) await compartilharPlanilha(data.relatorio, `relatorio_assinaturas_${data.ano}_${String(data.mes).padStart(2, '0')}.csv`);
    } finally {
      setBaixando(false);
    }
  }

  const mesAtual = mes ?? a?.mes ?? undefined;
  const anoAtual = ano ?? a?.ano ?? undefined;

  return (
    <TelaModulo
      titulo="Assinaturas"
      subtitulo={a?.competencia ?? 'Contracheques do mês'}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={consulta.refetch}
      atualizando={consulta.isRefetching}
      esqueleto="painel">
      <Pilulas opcoes={(painel.data?.anos ?? []).map((x) => ({ valor: x as number | undefined, rotulo: String(x) }))} valor={anoAtual} aoMudar={(v) => (setAno(v), mes == null ? setMes(a?.mes ?? undefined) : undefined)} />
      <Pilulas opcoes={(painel.data?.meses ?? []).map((m) => ({ valor: m.valor as number | undefined, rotulo: m.rotulo }))} valor={mesAtual} aoMudar={(v) => (setMes(v), ano == null ? setAno(a?.ano ?? undefined) : undefined)} />
      {a?.vazio ? (
        <EstadoVazio icone="receipt-outline" titulo="Nenhum contracheque importado" />
      ) : a ? (
        <>
          <View className="flex-row flex-wrap gap-4">
            <Indicador rotulo="Assinados" valor={`${a.percentual}%`} detalhe={`${a.assinados} de ${a.total}`} icone="create-outline" cor={estado.sucesso} />
            <Indicador rotulo="Não assinados" valor={String(a.nao_assinados)} icone="hourglass-outline" cor={estado.alerta} />
            <Indicador rotulo="Ativos sem contracheque" valor={String(a.sem_contracheque)} icone="person-remove-outline" cor={estado.perigo} />
          </View>
          {a.setores_pendentes.length ? (
            <Cartao style={{ padding: 16, gap: 6 }}>
              <Texto variante="rotulo" tom="fraco">
                Setores com assinatura pendente
              </Texto>
              <Texto variante="legenda">{a.setores_pendentes.join(' · ')}</Texto>
            </Cartao>
          ) : null}
          <Botao titulo="Baixar relatório (CSV)" icone="download-outline" variante="secundario" carregando={baixando} onPress={() => void relatorio()} />
          <Segmentado
            opcoes={[
              { valor: 'pendentes', rotulo: `Não assinaram (${a.pendentes.length})` },
              { valor: 'sem', rotulo: `Sem holerite (${a.pessoas_sem_contracheque.length})` },
            ]}
            valor={lista}
            aoMudar={setLista}
          />
          {lista === 'pendentes'
            ? a.pendentes.map((h) => (
                <Cartao key={h.id} onPress={() => router.push({ pathname: '/modulo/contracheque/[id]', params: { id: String(h.id) } } as unknown as Href)} style={{ padding: 14, gap: 4 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {h.pessoa.nome}
                    </Texto>
                    <Selo texto="Pendente" cor={estado.alerta} />
                  </View>
                  {h.pessoa.setor ? (
                    <Texto variante="legenda" tom="suave">
                      {h.pessoa.setor}
                    </Texto>
                  ) : null}
                </Cartao>
              ))
            : a.pessoas_sem_contracheque.map((p) => (
                <Cartao key={p.id} style={{ padding: 14, gap: 4 }}>
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {p.nome}
                  </Texto>
                  {p.setor ? (
                    <Texto variante="legenda" tom="suave">
                      {p.setor}
                    </Texto>
                  ) : null}
                </Cartao>
              ))}
        </>
      ) : null}
    </TelaModulo>
  );
}
