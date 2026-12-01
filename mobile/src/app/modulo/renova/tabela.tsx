import { useMemo } from 'react';
import { View } from 'react-native';

import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { COR_PADRAO, ROXO_RENOVA } from '@/components/modulos/renova/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { fontes } from '@/constants/theme';
import { useTabelaRenova } from '@/hooks/modulos/renova';
import { reais } from '@/utils/dinheiro';
import { comAlfa, dataHora } from '@/utils/formatar';

const sem = (t: string) =>
  t
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase();

/** Tabela de avaliação (a /renova/tabela/ da web): critérios de cada padrão e o valor de cada modelo nos quatro padrões. */
export default function TabelaRenova() {
  const { data, isPending, error, refetch, isRefetching } = useTabelaRenova();
  const { texto, setTexto, busca } = useBuscaAdiada();
  const precos = useMemo(() => {
    const alvo = sem(busca);
    return (data?.precos ?? []).filter((p) => !alvo || sem(`${p.modelo} ${p.armazenamento}`).includes(alvo));
  }, [data, busca]);

  return (
    <TelaModulo titulo="Tabela de avaliação" subtitulo="Vini Renova" carregando={isPending} erro={error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          <View style={{ gap: 10 }}>
            {data.padroes.map((p) => {
              const cor = COR_PADRAO[p.letra] ?? ROXO_RENOVA;
              return (
                <Cartao key={p.letra} style={{ padding: 14, gap: 6, borderLeftWidth: 4, borderLeftColor: cor }}>
                  <View className="flex-row items-center justify-between">
                    <Texto variante="corpoForte" style={{ color: cor }}>{`${p.letra} · ${p.nome}`}</Texto>
                    <Texto variante="legenda" tom="suave">
                      {p.desconto ? `−${p.desconto}% do valor A` : 'valor cheio'}
                    </Texto>
                  </View>
                  {p.criterios.map((c) => (
                    <Texto key={c} variante="legenda" tom="suave">{`• ${c}`}</Texto>
                  ))}
                </Cartao>
              );
            })}
          </View>
          {data.imagem ? <Botao titulo="Ver a tabela impressa" variante="fantasma" icone="image-outline" onPress={() => void abrirArquivo(data.imagem as string, 'Tabela de avaliação')} /> : null}
          <Campo icone="search" placeholder="Buscar modelo (ex.: 15 Pro 256)" value={texto} onChangeText={setTexto} autoCorrect={false} clearButtonMode="while-editing" />
          {data.atualizado_em ? (
            <Texto variante="legenda" tom="fraco">{`Tabela atualizada em ${dataHora(data.atualizado_em)}`}</Texto>
          ) : null}
          {precos.length ? (
            precos.map((p) => (
              <Cartao key={p.id} style={{ padding: 14, gap: 10 }}>
                <Texto variante="corpoForte">{`${p.modelo} · ${p.armazenamento}`}</Texto>
                <View className="flex-row gap-2">
                  {p.valores.map((v) => {
                    const cor = COR_PADRAO[v.letra] ?? ROXO_RENOVA;
                    return (
                      <View key={v.letra} style={{ flex: 1, padding: 8, borderRadius: 10, backgroundColor: comAlfa(cor, 0.1), alignItems: 'center', gap: 2 }}>
                        <Texto variante="legenda" style={{ color: cor, fontFamily: fontes.negrito }}>
                          {v.letra}
                        </Texto>
                        <Texto variante="legenda" numberOfLines={1} adjustsFontSizeToFit>
                          {reais(v.valor)}
                        </Texto>
                      </View>
                    );
                  })}
                </View>
              </Cartao>
            ))
          ) : (
            <EstadoVazio icone="search-outline" titulo="Nenhum modelo encontrado" texto="Tente outro nome ou armazenamento." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
