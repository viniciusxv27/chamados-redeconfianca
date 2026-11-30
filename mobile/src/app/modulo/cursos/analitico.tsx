import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { abrirArquivo, Indicador, TelaModulo } from '@/components/modulos/comum';
import { COR_SITUACAO, dataCurta } from '@/components/modulos/cursos/pecas';
import { compartilharPlanilha, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { BotaoIcone, Cartao, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAnalitico } from '@/hooks/modulos/cursos';
import { useCores } from '@/providers/tema';
import type { SituacaoCurso } from '@/services/modulos/cursos';
import { comAlfa, dataHora } from '@/utils/formatar';

const FILTROS: { valor: '' | SituacaoCurso; rotulo: string }[] = [
  { valor: '', rotulo: 'Todos' },
  { valor: 'NAO_FEZ', rotulo: 'Não fez' },
  { valor: 'RECUSADO', rotulo: 'Recusados' },
  { valor: 'CONFERIR', rotulo: 'Em conferência' },
  { valor: 'APROVADO', rotulo: 'Aprovados' },
];

/** Analítico de um curso (cursos/analitico.html): resumo, loja por loja e pessoa por pessoa. Só gestor. */
export default function AnaliticoCurso() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, error, refetch, isRefetching } = useAnalitico(Number(id) || 0);
  const [filtro, setFiltro] = useState<'' | SituacaoCurso>('');
  const cores = useCores();
  const r = data?.resumo;

  async function planilha() {
    const { data: novo } = await refetch(); // link de 5 min
    if (novo?.planilha) await compartilharPlanilha(novo.planilha, `cursos-analitico-${novo.curso.id}.csv`);
  }

  return (
    <TelaModulo
      titulo={data?.curso.titulo ?? 'Analítico'}
      subtitulo={data ? `${data.curso.tipo_nome} · prazo ${dataCurta(data.curso.prazo ?? '')}${data.encerrado ? ' · encerrado' : ''}` : undefined}
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      esqueleto="painel"
      direita={data ? <BotaoIcone icone="download-outline" rotulo="Baixar planilha" onPress={() => void planilha()} /> : undefined}>
      {data && r ? (
        <>
          <View className="flex-row flex-wrap gap-4">
            <Indicador rotulo="Conclusão (aprovados)" valor={`${r.conclusao}%`} detalhe={`${r.aprovados} de ${r.total}`} icone="ribbon-outline" cor={estado.sucesso} />
            <Indicador rotulo="Adesão (entregaram)" valor={`${r.adesao}%`} detalhe={`${r.entregues} de ${r.total}`} icone="pie-chart-outline" cor={marca[500]} />
            <Indicador rotulo="Pontualidade" valor={`${r.pontualidade}%`} detalhe={`${r.no_prazo} no prazo · ${r.depois_do_prazo} depois`} icone="time-outline" cor={estado.info} />
            <Indicador rotulo="Espera da conferência" valor={r.espera_media || '—'} detalhe={`${r.conferidos} conferido(s) · ${r.reenvios} reenviaram`} icone="hourglass-outline" cor={estado.alerta} />
          </View>

          <Texto variante="titulo3">Lojas</Texto>
          {data.lojas.map((l) => {
            const cor = l.conclusao >= 100 ? estado.sucesso : l.conclusao >= 50 ? estado.alerta : estado.perigo;
            return (
              <Cartao key={l.nome} style={{ padding: 14, gap: 8 }}>
                <View className="flex-row items-center gap-2">
                  <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                    {l.nome}
                  </Texto>
                  <Texto variante="corpoForte" style={{ color: cor }}>
                    {`${l.conclusao}%`}
                  </Texto>
                </View>
                <View style={{ height: 6, borderRadius: 3, backgroundColor: comAlfa(cor, 0.15), overflow: 'hidden' }}>
                  <View style={{ width: `${Math.min(100, l.conclusao)}%`, height: 6, borderRadius: 3, backgroundColor: cor }} />
                </View>
                <Texto variante="legenda" tom="fraco">
                  {`${l.aprovados} aprovado(s) · ${l.entregues} entregaram · ${l.faltou} faltaram · ${l.total} no total`}
                </Texto>
              </Cartao>
            );
          })}

          <Texto variante="titulo3">Pessoas</Texto>
          <Pilulas opcoes={FILTROS} valor={filtro} aoMudar={setFiltro} />
          {data.linhas
            .filter((l) => !filtro || l.situacao === filtro)
            .map((l) => {
              const cor = COR_SITUACAO[l.situacao];
              const conteudo = (
                <>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.pessoa.nome}
                    </Texto>
                    <Selo texto={l.situacao_nome} cor={cor} />
                  </View>
                  <Texto variante="legenda" tom="suave">
                    {[
                      l.loja,
                      l.envio ? `enviado ${dataHora(l.envio.enviado_em)}` : null,
                      l.no_prazo === true ? 'no prazo' : l.no_prazo === false ? 'depois do prazo' : null,
                      l.tentativas > 1 ? `${l.tentativas} envios` : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </Texto>
                  {l.envio?.url ? (
                    <Texto variante="legenda" tom="marca">
                      Ver comprovante
                    </Texto>
                  ) : null}
                </>
              );
              return l.envio?.url ? (
                <Pressionavel key={l.pessoa.id} onPress={() => void abrirArquivo(l.envio!.url!)} escala={0.99} accessibilityLabel={`Comprovante de ${l.pessoa.nome}`}>
                  <Cartao style={{ padding: 14, gap: 4, borderLeftWidth: 4, borderLeftColor: cor }}>{conteudo}</Cartao>
                </Pressionavel>
              ) : (
                <Cartao key={l.pessoa.id} style={{ padding: 14, gap: 4, borderLeftWidth: 4, borderLeftColor: cores.borda }}>
                  {conteudo}
                </Cartao>
              );
            })}
        </>
      ) : null}
    </TelaModulo>
  );
}
