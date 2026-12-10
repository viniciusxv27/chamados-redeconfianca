import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { compartilharPlanilha } from '@/components/modulos/mercadinho/formulario';
import { COR_PAGAR, COR_RECEBER, dataBR, fimDoMes, mesDe, rotuloMes } from '@/components/modulos/financeiro/pecas';
import { BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { useBaixas, useOpcoesFinanceiro } from '@/hooks/modulos/financeiro';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { financeiro, type TipoTitulo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';

/** Contas pagas / recebidas (as baixas do mês, como /financeiro/pagas/ e /recebidas/). */
export default function ListaBaixas() {
  const p = useLocalSearchParams<{ tipo?: string; loja?: string }>();
  const tipo: TipoTitulo = p.tipo === 'RECEBER' ? 'RECEBER' : 'PAGAR';
  const opcoes = useOpcoesFinanceiro(tipo);
  const cores = useCores();
  const [escolhido, setMes] = useState<string | null>(null);
  const mes = escolhido ?? (opcoes.data ? mesDe(opcoes.data.hoje) : null);
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');
  const [estornadas, setEstornadas] = useState<'' | '1' | 'todas'>('');
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 400);
    return () => clearTimeout(t);
  }, [texto]);
  const filtro = useMemo(
    () => (mes ? { de: `${mes}-01`, ate: fimDoMes(mes), q: busca || undefined, estornadas: estornadas || undefined, loja: p.loja || undefined } : {}),
    [mes, busca, estornadas, p.loja],
  );
  const consulta = useBaixas(tipo, filtro);
  const d = consulta.data;
  const cor = tipo === 'PAGAR' ? COR_PAGAR : COR_RECEBER;
  const [exportando, setExportando] = useState(false);

  // "Exportar" (08/12/2026): Excel com os filtros da tela e todas as linhas, total sem as estornadas.
  async function exportar() {
    setExportando(true);
    try {
      const { url, nome } = await financeiro.linkExportacaoBaixas(tipo, filtro);
      await compartilharPlanilha(url, nome);
    } catch (e) {
      Alert.alert('Não deu para exportar', mensagemDoErro(e));
    } finally {
      setExportando(false);
    }
  }

  return (
    <TelaModulo
      titulo={tipo === 'PAGAR' ? 'Contas pagas' : 'Contas recebidas'}
      subtitulo={mes ? rotuloMes(mes) : undefined}
      carregando={consulta.isPending || !mes}
      erro={consulta.error}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      direita={<BotaoIcone icone={exportando ? 'hourglass-outline' : 'download-outline'} rotulo="Exportar em Excel" onPress={() => (exportando || !mes ? undefined : void exportar())} />}>
      {mes ? (
        <View className="flex-row items-center justify-between">
          <BotaoIcone icone="chevron-back" rotulo="Mês anterior" onPress={() => setMes(mesDe(`${mes}-01`, -1))} />
          <Texto variante="titulo3">{rotuloMes(mes)}</Texto>
          <BotaoIcone icone="chevron-forward" rotulo="Próximo mês" onPress={() => setMes(mesDe(`${mes}-01`, 1))} />
        </View>
      ) : null}
      <Campo icone="search" placeholder="Descrição, fornecedor, documento…" value={texto} onChangeText={setTexto} autoCorrect={false} />
      <View className="flex-row flex-wrap gap-2">
        <Chip rotulo="Válidas" ativo={estornadas === ''} onPress={() => setEstornadas('')} />
        <Chip rotulo="Estornadas" ativo={estornadas === '1'} onPress={() => setEstornadas('1')} />
        <Chip rotulo="Todas" ativo={estornadas === 'todas'} onPress={() => setEstornadas('todas')} />
      </View>
      {d ? (
        <>
          <Cartao style={{ padding: 14, gap: 6 }}>
            <View className="flex-row justify-between">
              <Texto variante="legenda" tom="suave">{`${d.resultados.length} baixa(s)${d.limitado ? ' (as 500 mais novas)' : ''}`}</Texto>
              <Texto variante="corpoForte" style={{ color: cor }}>
                {reais(d.total)}
              </Texto>
            </View>
            <View className="flex-row justify-between">
              <Texto variante="legenda" tom="fraco">{`Juros e multa ${reais(d.total_juros)}`}</Texto>
              <Texto variante="legenda" tom="fraco">{`Descontos ${reais(d.total_desconto)}`}</Texto>
            </View>
          </Cartao>
          {d.resultados.length ? (
            <View className="gap-3">
              {d.resultados.map((b) => (
                <Cartao
                  key={b.id}
                  onPress={b.titulo ? () => router.push(`/modulo/financeiro/titulo/${b.titulo!.id}` as Href) : undefined}
                  style={{ padding: 14, gap: 6, opacity: b.estornada ? 0.7 : 1 }}>
                  <View className="flex-row items-start justify-between gap-3">
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpoForte" numberOfLines={2}>
                        {b.titulo?.descricao ?? '—'}
                        {b.titulo?.rotulo_parcela ? ` · ${b.titulo.rotulo_parcela}` : ''}
                      </Texto>
                      <Texto variante="legenda" tom="suave" numberOfLines={1}>
                        {[b.titulo?.pessoa_nome, b.titulo?.loja?.nome].filter(Boolean).join(' · ') || '—'}
                      </Texto>
                      <Texto variante="legenda" tom="fraco">{`${dataBR(b.data)} · ${b.conta?.nome ?? '—'} · ${b.forma_nome}`}</Texto>
                    </View>
                    <View className="items-end gap-1">
                      <Texto variante="corpoForte" style={b.estornada ? { textDecorationLine: 'line-through' } : undefined}>
                        {reais(b.total)}
                      </Texto>
                      {b.comprovante ? (
                        <Icone nome="attach" tamanho={18} cor={cores.texto3} />
                      ) : null}
                    </View>
                  </View>
                  {b.estornada ? <Selo texto={`Estornada — ${b.motivo_estorno ?? ''}`} cor={COR_PAGAR} /> : null}
                  {b.comprovante ? (
                    <Texto variante="legenda" tom="marca" onPress={() => void abrirArquivo(b.comprovante!, b.comprovante_nome ?? undefined)}>
                      Ver comprovante
                    </Texto>
                  ) : null}
                </Cartao>
              ))}
            </View>
          ) : (
            <EstadoVazio icone="checkmark-done-outline" titulo="Nada neste mês" texto="Troque o mês ou a busca." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
