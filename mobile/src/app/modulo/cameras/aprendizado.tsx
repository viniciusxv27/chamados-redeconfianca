import { View } from 'react-native';

import { irParaLoja, Secao } from '@/components/modulos/cameras/pecas';
import { Indicador, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { BotaoIcone, Cartao, Entrada, EstadoVazio, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAprendizadoCameras } from '@/hooks/modulos/cameras';
import { abrirNoPortal } from '@/utils/links';

const COR_RIGOR: Record<number, string> = { [-1]: estado.alerta, 0: '#6B7280', 1: estado.info, 2: estado.perigo };

/** A aba Aprendizado da web: o que já foi decidido por loja, câmera e tipo, o rigor que a análise aplica e o acerto da IA. */
export default function AprendizadoCameras() {
  const { data, isPending, error, refetch, isRefetching } = useAprendizadoCameras();

  return (
    <TelaModulo
      titulo="Aprendizado"
      subtitulo="O que as decisões ensinaram"
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={data ? <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => abrirNoPortal(data.caminho_web)} /> : undefined}>
      {data ? (
        <>
          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Decisões" valor={String(data.decididos)} detalhe={`${data.confirmados} furtos · ${data.falsos} falsos`} icone="checkmark-done-outline" cor={estado.info} />
            <Indicador
              rotulo="Acerto da IA"
              valor={data.acerto_ia == null ? '—' : `${data.acerto_ia}%`}
              detalhe={data.total_ia ? `${data.acertos_ia} de ${data.total_ia} alertas decididos` : 'Sem alerta decidido com análise'}
              icone="sparkles-outline"
              cor="#8E44AD"
            />
          </View>
          <Texto variante="legenda" tom="fraco">
            A IA acerta quando deu risco alto (50 ou mais) num furto confirmado e baixo num falso alarme. Cada decisão em um alerta ajusta o rigor daquela câmera.
          </Texto>

          {data.motivos.length ? (
            <Secao icone="close-circle-outline" titulo="Por que foram falsos alarmes">
              {data.motivos.map((m) => (
                <LinhaValor key={m.rotulo} rotulo={m.rotulo} valor={String(m.quantos)} />
              ))}
            </Secao>
          ) : null}

          <Texto variante="rotulo" tom="fraco" className="mt-1">
            Por câmera ({data.linhas.length})
          </Texto>
          {data.linhas.length ? (
            data.linhas.map((l, i) => (
              <Entrada key={`${l.loja_id}-${l.canal}-${l.tipo}`} indice={i < 10 ? i : 0}>
                <Cartao style={{ padding: 14, gap: 6 }}>
                  <Pressionavel onPress={() => irParaLoja(l.loja_id)} accessibilityLabel={`Abrir a loja ${l.loja}`}>
                    <Texto variante="corpoForte" tom="marca" numberOfLines={1}>
                      {l.loja}
                    </Texto>
                  </Pressionavel>
                  <Texto variante="legenda" tom="suave">
                    {l.canal} · {l.tipo}
                  </Texto>
                  <View className="flex-row flex-wrap items-center gap-2">
                    <Selo texto={l.rigor_rotulo} cor={COR_RIGOR[l.rigor] ?? '#6B7280'} ponto={false} />
                    <Texto variante="legenda" tom="fraco">
                      {l.confirmados} furto(s) · {l.falsos} falso(s){l.chance != null ? ` · chance de ser real ${l.chance}%` : ''}
                    </Texto>
                  </View>
                  {l.motivos.length ? (
                    <Texto variante="legenda" tom="fraco" numberOfLines={2}>
                      {l.motivos.map((m) => `${m.rotulo} (${m.quantos})`).join(' · ')}
                    </Texto>
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="school-outline" titulo="Nada aprendido ainda" texto="Quando os alertas forem marcados como furto ou falso alarme, cada câmera aparece aqui." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
