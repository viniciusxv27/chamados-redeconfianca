/**
 * Irregularidades da escala (/ponto/escala/irregularidades/ da web, painel do DP, 10/12/2026): os alertas de cada
 * loja na semana (loja descoberta, uma pessoa só, mais de 8h24, 7 dias sem folga, carga) e a sinalização para a
 * loja corrigir — ela vê o aviso no topo da escala e marca "Já corrigi".
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Folha } from '@/components/modulos/ponto/folha';
import { NavegaPeriodo } from '@/components/modulos/ponto/gestao';
import { dataCurta } from '@/components/modulos/ponto/pecas';
import { Botao, Campo, Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useIrregularidades, useSinalizar } from '@/hooks/modulos/ponto-escala';
import { mensagemDoErro } from '@/services/api';
import type { LojaIrregular } from '@/services/modulos/ponto-escala';
import { dataHora } from '@/utils/formatar';

const COR_NIVEL: Record<string, string> = { alto: estado.perigo, medio: estado.alerta, baixo: estado.info };

export default function IrregularidadesEscala() {
  const [inicio, setInicio] = useState('');
  const { data, isPending, isError, error, refetch, isRefetching } = useIrregularidades(inicio);
  const sinalizar = useSinalizar();
  const [loja, setLoja] = useState<LojaIrregular | null>(null);
  const [texto, setTexto] = useState('');
  const [abertas, setAbertas] = useState<Record<number, boolean>>({});

  function enviar() {
    if (!loja || !data) return;
    sinalizar.mutate(
      { inicio: data.semana_inicio, setor: loja.id, texto: texto.trim() },
      { onSuccess: (r) => (setLoja(null), Alert.alert('Escala', r.mensagem)), onError: (e) => Alert.alert('Não deu para sinalizar', mensagemDoErro(e)) },
    );
  }

  return (
    <TelaModulo titulo="Irregularidades da escala" subtitulo="Alertas por loja e o aviso para a loja corrigir" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <NavegaPeriodo rotulo={`${dataCurta(data.semana_inicio)} a ${dataCurta(data.semana_fim, true)}`} aoVoltar={() => setInicio(data.anterior)} aoAvancar={() => setInicio(data.proxima)} />
          <View className="flex-row flex-wrap gap-2">
            <Selo texto={`${data.lojas_com_alerta} loja(s) com alerta`} cor={data.lojas_com_alerta ? estado.perigo : estado.sucesso} />
            {Object.entries(data.tipos)
              .filter(([k]) => data.resumo[k])
              .map(([k, rotulo]) => (
                <Selo key={k} texto={`${rotulo}: ${data.resumo[k]}`} cor={k === 'carga' ? estado.alerta : estado.perigo} ponto={false} />
              ))}
          </View>
          {data.lojas.length ? (
            data.lojas.map((l, i) => {
              const todas = abertas[l.id];
              return (
                <Entrada key={l.id} indice={i < 8 ? i : 0}>
                  <Cartao style={{ padding: 14, gap: 8, borderLeftWidth: 4, borderLeftColor: l.total ? estado.perigo : estado.sucesso }}>
                    <View className="flex-row items-center gap-2">
                      <View className="flex-1">
                        <Texto variante="corpoForte">{l.nome}</Texto>
                        <Texto variante="legenda" tom="fraco">{`${l.pessoas} pessoa(s) na escala`}</Texto>
                      </View>
                      <Selo texto={l.total ? `${l.total} alerta(s)` : 'Sem alertas'} cor={l.total ? estado.perigo : estado.sucesso} />
                    </View>
                    {(todas ? l.alertas : l.alertas.slice(0, 4)).map((a, j) => (
                      <Texto key={`${a.tipo}-${j}`} variante="legenda" style={{ color: COR_NIVEL[a.nivel] ?? estado.alerta }}>
                        {`• ${a.texto}`}
                      </Texto>
                    ))}
                    {l.alertas.length > 4 ? (
                      <Botao titulo={todas ? 'Ver menos' : `Ver os ${l.alertas.length} alertas`} variante="fantasma" tamanho="sm" onPress={() => setAbertas((x) => ({ ...x, [l.id]: !x[l.id] }))} />
                    ) : null}
                    {l.sinalizacoes.map((s) => (
                      <View key={s.id} className="gap-1" style={{ paddingTop: 4 }}>
                        <Texto variante="legenda" style={{ color: s.corrigida_em ? estado.sucesso : estado.perigo }}>
                          {s.corrigida_em ? `Corrigida por ${s.corrigida_por ?? '—'} · ${dataHora(s.corrigida_em)}` : `Sinalizada por ${s.por ?? '—'} · ${dataHora(s.em)}`}
                        </Texto>
                        <Texto variante="legenda" tom="suave">
                          {s.texto}
                        </Texto>
                      </View>
                    ))}
                    {l.pode_sinalizar ? (
                      <Botao
                        titulo={l.aberta ? 'Sinalizar de novo' : 'Sinalizar a loja'}
                        icone="flag-outline"
                        variante="secundario"
                        tamanho="sm"
                        onPress={() => {
                          setTexto(l.sugestao);
                          setLoja(l);
                        }}
                      />
                    ) : null}
                  </Cartao>
                </Entrada>
              );
            })
          ) : (
            <EstadoVazio icone="shield-checkmark-outline" titulo="Nenhuma loja com escala" texto="As lojas com alguém escalado na semana aparecem aqui." />
          )}
        </>
      ) : null}

      <Folha aberta={!!loja} titulo={loja ? `Sinalizar · ${loja.nome}` : 'Sinalizar'} aoFechar={() => setLoja(null)}>
        <Texto variante="legenda" tom="suave">
          A loja vê o aviso no topo da escala da semana e marca “Já corrigi”.
        </Texto>
        <Campo rotulo="O que a loja precisa corrigir" value={texto} onChangeText={setTexto} multiline maxLength={2000} />
        <Botao titulo="Sinalizar" icone="flag-outline" desativado={!texto.trim()} carregando={sinalizar.isPending} onPress={enviar} />
      </Folha>
    </TelaModulo>
  );
}
