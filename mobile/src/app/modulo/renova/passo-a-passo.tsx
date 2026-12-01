import { View } from 'react-native';

import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { Aviso, ROXO_RENOVA } from '@/components/modulos/renova/pecas';
import { Botao, Cartao, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { usePassoAPasso } from '@/hooks/modulos/renova';

const COR_FAIXA: Record<string, string> = { verde: estado.sucesso, amarelo: estado.alerta, vermelho: estado.perigo };

/** Passo a passo da avaliação (a /renova/passo-a-passo/ da web), com os impressos para abrir. */
export default function PassoAPassoRenova() {
  const { data, isPending, error, refetch, isRefetching } = usePassoAPasso();
  return (
    <TelaModulo titulo="Passo a passo" subtitulo="Vini Renova" carregando={isPending} erro={error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          {data.passos.map((p, n) => (
            <Cartao key={p.chave} style={{ padding: 16, gap: 8 }}>
              <Texto variante="corpoForte" style={{ color: ROXO_RENOVA }}>{`${n + 1}. ${p.titulo}`}</Texto>
              {p.itens.map((item, i) => (
                <Texto key={i} variante="corpo">
                  {p.numerado ? `${i + 1}. ${item}` : `• ${item}`}
                </Texto>
              ))}
              {p.faixas.map((f, i) => (
                <View key={i} className="flex-row items-start gap-2">
                  {f.cor ? <View style={{ width: 10, height: 10, borderRadius: 5, marginTop: 6, backgroundColor: COR_FAIXA[f.cor] ?? ROXO_RENOVA }} /> : null}
                  <Texto variante="legenda" tom="suave" className="flex-1">
                    {f.faixa ? `${f.faixa}: ${f.texto}` : f.texto}
                  </Texto>
                </View>
              ))}
              {p.alerta ? <Aviso texto={p.alerta} cor={estado.alerta} icone="warning-outline" /> : null}
            </Cartao>
          ))}
          <View className="gap-3">
            {data.imagem ? <Botao titulo="Ver o impresso do passo a passo" variante="secundario" icone="image-outline" onPress={() => void abrirArquivo(data.imagem as string, 'Passo a passo')} /> : null}
            {data.imagem_checklist ? <Botao titulo="Ver o checklist impresso" variante="fantasma" icone="document-outline" onPress={() => void abrirArquivo(data.imagem_checklist as string, 'Checklist')} /> : null}
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}
